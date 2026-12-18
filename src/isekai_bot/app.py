"""Application composition root."""

from __future__ import annotations

import logging
import platform
import queue
from collections.abc import Callable

from isekai_bot import APP_NAME, RELEASE_ID, __version__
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
from isekai_bot.ui.controllers.diagnostics_controller import DiagnosticsController
from isekai_bot.ui.main_window import MainWindow
from isekai_bot.ui.theme.theme_manager import ThemeManager
from isekai_bot.vision.capture_storage import CaptureStorageManager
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
    controller = DiagnosticsController(
        paths=paths,
        config=config,
        config_manager=config_manager,
        state_manager=StateManager(),
        window_manager=WindowManager(),
        capture_service=ScreenCaptureService(),
        storage_manager=storage_manager,
        execution_guard=ExecutionGuard(),
        ui_queue=ui_queue,
    )

    theme_manager = ThemeManager(config.ui.theme)
    window = MainWindow(
        controller=controller,
        theme_manager=theme_manager,
        ui_queue=ui_queue,
        log_queue=log_queue,
    )
    window.mainloop()
    return 0
