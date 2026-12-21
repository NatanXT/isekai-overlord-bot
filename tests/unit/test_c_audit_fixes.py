"""Regression and integration tests for R0.1.0-C pre-approval audit fixes."""

from __future__ import annotations

import queue
import time
from datetime import datetime
from pathlib import Path

import customtkinter as ctk
import cv2
import numpy as np

from isekai_bot.core.config import ConfigManager
from isekai_bot.core.paths import AppPaths, ensure_directories, resolve_app_paths
from isekai_bot.core.state import AppState, StateManager
from isekai_bot.platform.windows.window_models import (
    MonitorInfo,
    WindowGeometry,
    WindowIdentity,
    WindowInfo,
    WindowState,
)
from isekai_bot.safety.execution_guard import ExecutionGuard
from isekai_bot.ui.components.recognition_panel import RecognitionPanel
from isekai_bot.ui.controllers.diagnostics_controller import DiagnosticsController
from isekai_bot.ui.controllers.recognition_controller import RecognitionController
from isekai_bot.ui.theme.tokens import DARK_TOKENS
from isekai_bot.vision.calibration.calibration_service import (
    CalibrationService,
    compute_image_source_id,
)
from isekai_bot.vision.capture_storage import CaptureStorageManager
from isekai_bot.vision.recognition.color_analyzer import ColorAnalyzer
from isekai_bot.vision.recognition.decision_engine import DecisionEngine
from isekai_bot.vision.recognition.game_state_detector import GameStateDetector
from isekai_bot.vision.recognition.models import (
    GameScreenState,
    ProposedActionType,
)
from isekai_bot.vision.recognition.recognition_service import RecognitionService
from isekai_bot.vision.recognition.template_cache import TemplateCache
from isekai_bot.vision.screen_capture import ScreenCaptureService


def _make_paths(root: Path) -> AppPaths:
    paths = resolve_app_paths(bootstrap_dir=root / "bootstrap", data_root=root / "data")
    ensure_directories(paths)
    return paths


def _make_window(minimized: bool = False, width: int = 320, height: int = 240) -> WindowInfo:
    ident = WindowIdentity(
        hwnd=12345,
        pid=999,
        process_name="IsekaiWaifuOverlord.exe",
        executable_path=None,
        class_name="UnityWndClass",
        process_created_at=123456,
        session_id="sess_test",
    )
    geom = WindowGeometry(
        window_left=0,
        window_top=0,
        window_width=width,
        window_height=height,
        client_left=0,
        client_top=0,
        client_width=width,
        client_height=height,
    )
    mon = MonitorInfo(
        name="DISPLAY1",
        left=0,
        top=0,
        right=1920,
        bottom=1080,
        width=1920,
        height=1080,
        is_primary=True,
        dpi_x=96,
        scale_percent=100,
    )
    return WindowInfo(
        identity=ident,
        title="IsekaiWaifuOverlord",
        geometry=geom,
        state=WindowState(
            is_visible=True,
            is_minimized=minimized,
            is_foreground=True,
            is_valid=True,
        ),
        monitor=mon,
        updated_at=datetime.now(),
    )


class _FakeWindowManager:
    def __init__(self, win: WindowInfo) -> None:
        self._win = win

    def refresh_window(self, identity: WindowIdentity) -> WindowInfo:
        return self._win

    def get_virtual_screen_bounds(self) -> tuple[int, int, int, int]:
        return (0, 0, 1920, 1080)

    def is_validated_game_window(self, window: WindowInfo, **_kwargs) -> bool:
        return True


class _FakeScreenBackend:
    def __init__(self, bgra: np.ndarray) -> None:
        self._bgra = bgra

    def grab_bgra(self, region: dict[str, int]) -> np.ndarray:
        return self._bgra


def test_end_to_end_live_capture_pipeline_panel_to_recognizer(
    ctk_root: ctk.CTk, tmp_path: Path
) -> None:
    paths = _make_paths(tmp_path)
    cm = ConfigManager(paths.config_file)
    cfg = cm.load()
    ui_q: queue.Queue = queue.Queue()

    # Build synthetic scene + calibrated profile
    scene_bgr = np.full((240, 320, 3), 20, dtype=np.uint8)
    btn = np.random.default_rng(77).integers(50, 230, size=(32, 64, 3), dtype=np.uint8)
    scene_bgr[160:192, 120:184] = btn
    scene_bgra = cv2.cvtColor(scene_bgr, cv2.COLOR_BGR2BGRA)

    cal = CalibrationService(paths)
    profile = cal.create_profile("LivePipe", "", None)
    profile.client_width = 320
    profile.client_height = 240
    cal.profiles_repo.save(profile)
    cal.save_new_reference(
        profile,
        "forge.auto_button",
        scene_bgr,
        120,
        160,
        64,
        32,
        compute_image_source_id(scene_bgr),
    )

    win = _make_window(minimized=False, width=320, height=240)
    fake_wm = _FakeWindowManager(win)
    storage = CaptureStorageManager(paths, cfg.storage)
    diag = DiagnosticsController(
        paths=paths,
        config=cfg,
        config_manager=cm,
        state_manager=StateManager(),
        window_manager=fake_wm,  # type: ignore[arg-type]
        capture_service=ScreenCaptureService(backend=_FakeScreenBackend(scene_bgra)),
        storage_manager=storage,
        execution_guard=ExecutionGuard(),
        ui_queue=ui_q,
    )
    # Set active connected session on DiagnosticsController
    diag._state_manager.transition_to(AppState.CONNECTED, message="Conectado")
    with diag._session_lock:
        diag._connected_identity = win.identity
        diag._connected_window = win
        diag._session_id = win.identity.session_id

    rec = RecognitionService(paths.calibration_templates_dir, cal.catalog)
    rec_ctrl = RecognitionController(
        recognition_service=rec,
        state_detector=GameStateDetector(rec, ColorAnalyzer()),
        decision_engine=DecisionEngine(),
        ui_queue=ui_q,
    )

    top = ctk.CTkToplevel(ctk_root)
    try:
        panel = RecognitionPanel(
            top,
            tokens=DARK_TOKENS,
            controller=rec_ctrl,
            calibration_service=cal,
            get_active_profile=lambda: profile,
            get_connected_window=lambda: diag.connected_window,
            capture_live_bgr=diag.capture_live_frame_bgr,
            capture_live_with_reason=diag.capture_live_frame_with_reason,
            get_session_id=lambda: win.identity.session_id,
            on_toast=lambda _m, _l: None,
        )
        panel._on_analyze_live()

        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline:
            while not ui_q.empty():
                ui_q.get_nowait()()
            if rec_ctrl.last_snapshot is not None:
                break
            time.sleep(0.02)

        assert rec_ctrl.last_snapshot is not None
        assert rec_ctrl.last_snapshot.state == GameScreenState.FORGE_IDLE
        assert rec_ctrl.last_snapshot.is_offline is False
        assert rec_ctrl.last_decision is not None
        assert rec_ctrl.last_decision.action == ProposedActionType.PROPOSE_OPEN_AUTO
        # Ensure live recognition did NOT auto-save captures
        assert list(paths.captures_dir.glob("*.png")) == []
    finally:
        rec_ctrl.shutdown()
        diag.shutdown()
        top.destroy()


def test_monitoring_stops_after_consecutive_capture_failures(tmp_path: Path) -> None:
    paths = _make_paths(tmp_path)
    ui_q: queue.Queue = queue.Queue()
    cal = CalibrationService(paths)
    profile = cal.create_profile("FailMon", "", None)
    rec = RecognitionService(paths.calibration_templates_dir, cal.catalog)
    ctrl = RecognitionController(
        recognition_service=rec,
        state_detector=GameStateDetector(rec, ColorAnalyzer()),
        decision_engine=DecisionEngine(),
        ui_queue=ui_q,
    )
    try:
        ctrl.start_monitoring()
        assert ctrl.is_monitoring is True
        for _ in range(3):
            ctrl._run_live_capture_and_analysis(
                capture_with_reason_fn=lambda: (None, "Falha de captura temporária", "s1"),
                profile=profile,
                source_label="Mon",
                get_window_fn=lambda: None,
                selected_rarity_element_id=None,
                gen=ctrl._generation,
            )
        assert ctrl.is_monitoring is False
    finally:
        ctrl.shutdown()


def test_template_cache_enforces_max_bytes_and_invalidation(tmp_path: Path) -> None:
    paths = _make_paths(tmp_path)
    cal = CalibrationService(paths)
    profile = cal.create_profile("CacheTest", "", None)
    img = np.random.default_rng(5).integers(0, 255, size=(120, 160, 3), dtype=np.uint8)
    ref = cal.save_new_reference(
        profile, "forge.auto_button", img, 10, 10, 80, 60, compute_image_source_id(img)
    )

    # Cache with 1 MB min floor, then test normal insert + invalidation
    cache = TemplateCache(max_entries=4, max_bytes=1024 * 1024)
    cal.register_template_invalidation_listener(cache.invalidate_template)
    entry = cache.get_or_load(paths.calibration_templates_dir, ref)
    assert cache.entry_count == 1
    assert cache.current_bytes == entry.byte_size

    # Delete reference -> listener must invalidate cache
    cal.delete_reference(profile, ref.reference_id)
    assert cache.entry_count == 0
    assert cache.current_bytes == 0

    # Oversized entry (> max_bytes) must NOT remain cached
    small_cache = TemplateCache(max_entries=4, max_bytes=1024)
    small_cache._max_bytes = 100
    ref2 = cal.save_new_reference(
        profile, "forge.start_button", img, 10, 10, 50, 50, compute_image_source_id(img)
    )
    loaded = small_cache.get_or_load(paths.calibration_templates_dir, ref2)
    assert loaded.byte_size > 100
    assert small_cache.entry_count == 0
