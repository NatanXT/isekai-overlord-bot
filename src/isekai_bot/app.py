"""Application composition root."""

from __future__ import annotations

import logging
import os
import platform
import queue
from collections.abc import Callable

from isekai_bot import APP_NAME, RELEASE_ID, __version__
from isekai_bot.automation.session_history import SessionHistoryStore
from isekai_bot.core.config import ConfigManager
from isekai_bot.core.logger import LogRecordEntry, configure_logging
from isekai_bot.core.paths import (
    ensure_directories,
    get_default_bootstrap_dir,
    resolve_app_paths,
    validate_data_root_path,
)
from isekai_bot.core.state import StateManager
from isekai_bot.platform.windows.dpi import configure_dpi_awareness
from isekai_bot.platform.windows.window_manager import WindowManager
from isekai_bot.safety.execution_guard import ExecutionGuard
from isekai_bot.ui.controllers.automation_controller import AutomationController
from isekai_bot.ui.controllers.calibration_controller import CalibrationController
from isekai_bot.ui.controllers.diagnostics_controller import DiagnosticsController
from isekai_bot.ui.controllers.recognition_controller import RecognitionController
from isekai_bot.ui.main_window import MainWindow
from isekai_bot.ui.theme.theme_manager import ThemeManager
from isekai_bot.vision.calibration.calibration_service import CalibrationService
from isekai_bot.vision.capture_storage import CaptureStorageManager
from isekai_bot.vision.recognition import (
    ColorAnalyzer,
    DecisionEngine,
    GameStateDetector,
    RecognitionService,
)
from isekai_bot.vision.screen_capture import ScreenCaptureService


def run_app() -> int:
    """Initialize DPI, bootstrap config, data_root, logging, storage, and GUI."""
    dpi_result = configure_dpi_awareness()

    bootstrap_dir = get_default_bootstrap_dir()
    bootstrap_dir.mkdir(parents=True, exist_ok=True)
    config_manager = ConfigManager(config_file=bootstrap_dir / "settings.json")
    config = config_manager.load()

    custom_root = config.storage.data_root
    startup_warning: str | None = None
    if custom_root:
        validation = validate_data_root_path(custom_root)
        if not validation.is_valid:
            startup_warning = (
                f"Diretório personalizado indisponível ({custom_root}): {validation.reason}. "
                "Usando diretório padrão temporariamente sem alterar sua configuração."
            )
            custom_root = None

    paths = resolve_app_paths(bootstrap_dir=bootstrap_dir, data_root=custom_root)
    ensure_directories(paths)

    log_queue: queue.Queue[LogRecordEntry] = queue.Queue(maxsize=500)
    configure_logging(logs_dir=paths.logs_dir, ui_queue=log_queue)

    logger = logging.getLogger(__name__)
    logger.info("Iniciando %s %s (pacote %s)", APP_NAME, RELEASE_ID, __version__)
    logger.info(
        "Ambiente: %s %s | Python %s | DPI: %s | DataRoot: %s",
        platform.system(),
        platform.release(),
        platform.python_version(),
        dpi_result.mode,
        paths.data_root,
    )
    if startup_warning:
        logger.warning(startup_warning)

    storage_manager = CaptureStorageManager(paths=paths, settings=config.storage)
    storage_manager.clean_stale_temp_files()
    if config.storage.retention_enabled and config.storage.cleanup_on_startup:
        cleanup_res = storage_manager.apply_retention()
        logger.info("Retenção na inicialização: %s", cleanup_res.summary)

    ui_queue: queue.Queue[Callable[[], None]] = queue.Queue()
    window_manager = WindowManager()
    controller = DiagnosticsController(
        paths=paths,
        config=config,
        config_manager=config_manager,
        state_manager=StateManager(),
        window_manager=window_manager,
        capture_service=ScreenCaptureService(),
        storage_manager=storage_manager,
        execution_guard=ExecutionGuard(),
        ui_queue=ui_queue,
    )

    calibration_service = CalibrationService(paths=paths)
    calibration_controller = CalibrationController(
        service=calibration_service,
        storage_manager=storage_manager,
        ui_queue=ui_queue,
    )

    recognition_service = RecognitionService(
        templates_dir=paths.calibration_templates_dir,
        catalog=calibration_service.catalog,
        default_threshold=config.recognition.default_threshold,
        search_margin_px=config.recognition.search_margin_px,
    )
    calibration_service.register_template_invalidation_listener(
        recognition_service.cache.invalidate_template
    )
    state_detector = GameStateDetector(
        recognition_service=recognition_service,
        color_analyzer=ColorAnalyzer(),
    )
    recognition_controller = RecognitionController(
        recognition_service=recognition_service,
        state_detector=state_detector,
        decision_engine=DecisionEngine(),
        ui_queue=ui_queue,
    )
    automation_controller = AutomationController(
        recognition_service=recognition_service,
        state_detector=state_detector,
        window_manager=window_manager,
        capture_with_reason_fn=controller.capture_live_frame_with_reason,
        get_window_fn=lambda: controller.connected_window,
        ui_queue=ui_queue,
        session_history=SessionHistoryStore(paths.metadata_dir),
    )

    theme_manager = ThemeManager(config.ui.theme)
    window = MainWindow(
        controller=controller,
        theme_manager=theme_manager,
        ui_queue=ui_queue,
        log_queue=log_queue,
        calibration_controller=calibration_controller,
        recognition_controller=recognition_controller,
        automation_controller=automation_controller,
    )
    if os.environ.get("ISEKAI_BOT_SMOKE_EXIT") == "1":
        window.after(500, lambda: (controller.shutdown(), window.destroy()))
    window.mainloop()
    return 0
