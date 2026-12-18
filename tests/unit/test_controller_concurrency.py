"""Unit tests for DiagnosticsController session generation and capture invalidation."""

from __future__ import annotations

import queue
from datetime import datetime
from pathlib import Path

import numpy as np

from isekai_bot.core.config import AppConfig, ConfigManager
from isekai_bot.core.paths import ensure_directories, resolve_app_paths
from isekai_bot.core.state import AppState, StateManager
from isekai_bot.platform.windows.window_manager import WindowManager
from isekai_bot.platform.windows.window_models import (
    WindowGeometry,
    WindowIdentity,
    WindowInfo,
    WindowState,
)
from isekai_bot.safety.execution_guard import ExecutionGuard
from isekai_bot.ui.controllers.diagnostics_controller import DiagnosticsController
from isekai_bot.vision.capture_storage import CaptureStorageManager
from isekai_bot.vision.screen_capture import ScreenCaptureService


class FakeBackend:
    def __init__(self, win: WindowInfo) -> None:
        self.win = win

    def enumerate_windows(self) -> list[WindowInfo]:
        return [self.win]

    def inspect_hwnd(self, _hwnd: int) -> WindowInfo:
        return self.win

    def get_virtual_screen_bounds(self) -> tuple[int, int, int, int]:
        return (0, 0, 1920, 1080)


class FakeMss:
    def grab_bgra(self, _region: dict[str, int]) -> np.ndarray:
        return np.zeros((48, 64, 4), dtype=np.uint8)


def _make_controller(tmp_path: Path) -> tuple[DiagnosticsController, WindowInfo]:
    paths = resolve_app_paths(bootstrap_dir=tmp_path / "boot", data_root=tmp_path / "data")
    ensure_directories(paths)
    cfg = AppConfig.default()
    cfg.storage.min_free_disk_mb = 1
    cm = ConfigManager(paths.config_file)
    win = WindowInfo(
        identity=WindowIdentity(
            hwnd=123,
            pid=456,
            process_name="IsekaiWaifuOverlord.exe",
            title="IsekaiWaifuOverlord",
        ),
        title="IsekaiWaifuOverlord",
        geometry=WindowGeometry(0, 0, 64, 48, 0, 0, 64, 48),
        state=WindowState(is_visible=True, is_minimized=False, is_foreground=True),
        monitor=None,
        updated_at=datetime.now(),
    )
    ctrl = DiagnosticsController(
        paths=paths,
        config=cfg,
        config_manager=cm,
        state_manager=StateManager(),
        window_manager=WindowManager(backend=FakeBackend(win), own_pid=999),
        capture_service=ScreenCaptureService(backend=FakeMss()),
        storage_manager=CaptureStorageManager(paths, cfg.storage),
        execution_guard=ExecutionGuard(),
        ui_queue=queue.Queue(),
    )
    return (ctrl, win)


def test_stale_session_capture_is_discarded_after_disconnect(tmp_path: Path) -> None:
    ctrl, win = _make_controller(tmp_path)
    try:
        ctrl._run_connect(win.identity, gen=0, sess_id="stale-session")
        assert ctrl.state == AppState.DISCONNECTED
        assert ctrl.connected_window is None

        ctrl._session_generation = 1
        ctrl._session_id = "active-1"
        ctrl._state_manager.transition_to(AppState.CONNECTED)
        ctrl._run_capture(win.identity, gen=0, sess_id="stale-session")
        assert ctrl.last_capture is None
    finally:
        ctrl.shutdown()


def test_disconnect_invalidates_last_capture_and_session(tmp_path: Path) -> None:
    ctrl, win = _make_controller(tmp_path)
    try:
        ctrl._session_generation = 1
        ctrl._session_id = "active-1"
        ctrl._run_connect(win.identity, gen=1, sess_id="active-1")
        assert ctrl.state == AppState.CONNECTED

        ctrl._state_manager.transition_to(AppState.CAPTURING)
        ctrl._run_capture(win.identity, gen=1, sess_id="active-1")
        assert ctrl.last_capture is not None

        ctrl.disconnect()
        assert ctrl.state == AppState.DISCONNECTED
        assert ctrl.last_capture is None
        assert ctrl.session_id is None
    finally:
        ctrl.shutdown()
