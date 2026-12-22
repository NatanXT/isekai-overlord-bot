"""GUI smoke test ensuring MainWindow boots cleanly on Automação with all 6 tabs."""

from __future__ import annotations

import queue
import tkinter as tk
from pathlib import Path

import pytest

from isekai_bot.core.config import ConfigManager
from isekai_bot.core.paths import ensure_directories, resolve_app_paths
from isekai_bot.core.state import StateManager
from isekai_bot.platform.windows.window_manager import WindowManager
from isekai_bot.safety.execution_guard import ExecutionGuard
from isekai_bot.ui.controllers.diagnostics_controller import DiagnosticsController
from isekai_bot.ui.main_window import MainWindow
from isekai_bot.ui.theme.theme_manager import ThemeManager
from isekai_bot.vision.capture_storage import CaptureStorageManager
from isekai_bot.vision.screen_capture import ScreenCaptureService


@pytest.mark.gui
def test_main_window_smoke_clean_environment(tmp_path: Path) -> None:
    bootstrap_dir = tmp_path / "bootstrap"
    bootstrap_dir.mkdir(parents=True, exist_ok=True)
    config_manager = ConfigManager(config_file=bootstrap_dir / "settings.json")
    config = config_manager.load()
    paths = resolve_app_paths(bootstrap_dir=bootstrap_dir, data_root=None)
    ensure_directories(paths)

    ui_queue: queue.Queue = queue.Queue()
    log_queue: queue.Queue = queue.Queue()
    controller = DiagnosticsController(
        paths=paths,
        config=config,
        config_manager=config_manager,
        state_manager=StateManager(),
        window_manager=WindowManager(),
        capture_service=ScreenCaptureService(),
        storage_manager=CaptureStorageManager(paths=paths, settings=config.storage),
        execution_guard=ExecutionGuard(),
        ui_queue=ui_queue,
    )

    try:
        window = MainWindow(
            controller=controller,
            theme_manager=ThemeManager(config.ui.theme),
            ui_queue=ui_queue,
            log_queue=log_queue,
        )
    except tk.TclError as exc:
        pytest.skip(f"Display Tkinter indisponivel neste ambiente: {exc}")

    try:
        window.update()
        assert window.winfo_width() >= 900
        assert window.winfo_height() >= 600
        for tab_name in (
            "Automação",
            "Calibração visual",
            "Reconhecimento visual",
            "Diagnóstico",
            "Armazenamento",
            "Auditoria",
        ):
            window._tabs.set(tab_name)
            window.update()
    finally:
        controller.shutdown()
        window.destroy()
