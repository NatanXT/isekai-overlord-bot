"""Regression tests for R0.1.0-Z.7 (7-screen calibration, Z7-01..Z7-05, E2E simulation)."""

from __future__ import annotations

import queue
import time
from datetime import datetime
from pathlib import Path

import customtkinter as ctk
import cv2
import numpy as np
import pytest

from isekai_bot.core.config import AppConfig
from isekai_bot.core.exceptions import CaptureBackendError, WindowUnavailableError
from isekai_bot.core.paths import ensure_directories, resolve_app_paths
from isekai_bot.platform.windows.window_manager import WindowManager
from isekai_bot.platform.windows.window_models import (
    MonitorInfo,
    WindowGeometry,
    WindowIdentity,
    WindowInfo,
    WindowState,
)
from isekai_bot.ui.components.guided_calibration_view import GuidedCalibrationView
from isekai_bot.ui.controllers.calibration_controller import CalibrationController
from isekai_bot.ui.theme.tokens import DARK_TOKENS
from isekai_bot.vision.calibration.calibration_service import CalibrationService
from isekai_bot.vision.calibration.guided_wizard import (
    QUICK_SCREEN_STEPS,
    GuidedJourneyManager,
    JourneyStepState,
)
from isekai_bot.vision.calibration.models import SamplePolarity
from isekai_bot.vision.capture_storage import CaptureStorageManager
from isekai_bot.vision.recognition.game_state_detector import GameStateDetector
from isekai_bot.vision.recognition.models import (
    BoundingBox,
    ElementRecognitionResult,
    RaritySelectorState,
    RecognitionStatus,
)
from isekai_bot.vision.screen_capture import ScreenCaptureService


def _det(eid: str, box: BoundingBox) -> ElementRecognitionResult:
    return ElementRecognitionResult(
        element_id=eid,
        friendly_name=eid,
        status=RecognitionStatus.DETECTED,
        score=0.95,
        detected_box=box,
        session_id="s1",
        frame_id="f1",
    )


def test_z7_01_multi_element_screen_completion_and_extra_jump(
    ctk_root: ctk.CTk, tmp_path: Path
) -> None:
    paths = resolve_app_paths(tmp_path / "data")
    ensure_directories(paths)
    svc = CalibrationService(paths)
    prof = svc.create_profile("Z7", client_width=800, client_height=600)
    ui_q: queue.Queue = queue.Queue()
    ctrl = CalibrationController(
        service=svc,
        storage_manager=CaptureStorageManager(paths, AppConfig().storage),
        ui_queue=ui_q,
    )
    ctrl.set_active_profile(prof, None)

    mgr = GuidedJourneyManager(
        progress_file=paths.metadata_dir / "guided_progress.json",
        catalog=svc.catalog,
        templates_dir=paths.calibration_templates_dir,
        steps=QUICK_SCREEN_STEPS,
    )
    screen2 = QUICK_SCREEN_STEPS[1]  # Tela 2 - Menu Auto (5 elements)
    img = np.full((300, 400, 3), 50, dtype=np.uint8)
    cv2.rectangle(img, (20, 20), (120, 60), (180, 180, 80), -1)

    try:
        # Save only the primary element (forge.auto_dialog) -> screen 2 must NOT be SAVED yet
        svc.save_new_reference(
            profile=prof,
            element_id="forge.auto_dialog",
            image_bgr=img,
            x=20,
            y=20,
            width=80,
            height=30,
            source_image_id="img1",
            source_kind="live",
            source_label="cap",
        )
        assert mgr.get_step_state(prof, screen2) == JourneyStepState.PENDING_REVIEW
        assert len(mgr.missing_elements_for_step(prof, screen2)) == 4

        view = GuidedCalibrationView(
            ctk_root,
            tokens=DARK_TOKENS,
            controller=ctrl,
            journey_manager=mgr,
        )
        view.jump_to_element("forge.start_button")
        assert view.current_step.step_id == "screen_auto_menu"
        assert view._active_element_id == "forge.start_button"
        assert ctrl.selected_element_id == "forge.start_button"

        # Save remaining 4 elements on the same image -> screen 2 becomes SAVED
        for idx, eid in enumerate(screen2.extra_element_ids):
            svc.save_new_reference(
                profile=prof,
                element_id=eid,
                image_bgr=img,
                x=20 + idx * 10,
                y=20,
                width=40,
                height=25,
                source_image_id="img1",
                source_kind="live",
                source_label="cap",
            )
        assert mgr.missing_elements_for_step(prof, screen2) == []
        assert mgr.get_step_state(prof, screen2) == JourneyStepState.SAVED
    finally:
        ctrl.shutdown()


def test_z7_02_delayed_save_aborts_on_selection_change_and_confirms_on_success(
    tmp_path: Path,
) -> None:
    paths = resolve_app_paths(tmp_path / "data")
    ensure_directories(paths)
    svc = CalibrationService(paths)
    prof = svc.create_profile("Z7_02", client_width=400, client_height=300)
    ui_q: queue.Queue = queue.Queue()
    ctrl = CalibrationController(
        service=svc,
        storage_manager=CaptureStorageManager(paths, AppConfig().storage),
        ui_queue=ui_q,
    )
    try:
        ctrl.set_active_profile(prof, None)
        img = np.full((300, 400, 3), 40, dtype=np.uint8)
        ctrl.load_live_capture(img, "cap")
        ctrl.select_element("forge.auto_button")
        ctrl.set_current_roi((10, 10, 60, 40))

        outcomes: list[tuple[bool, str]] = []
        # Simulate selection/ROI changing right after queuing save
        ctrl.save_new_reference_async(
            "teste atraso",
            SamplePolarity.POSITIVE,
            on_completed=lambda ok, msg: outcomes.append((ok, msg)),
        )
        ctrl.select_element("forge.start_button")
        deadline = time.monotonic() + 2.0
        while not outcomes and time.monotonic() < deadline:
            while not ui_q.empty():
                ui_q.get_nowait()()
            time.sleep(0.02)
        assert len(outcomes) == 1
        assert outcomes[0][0] is False

        # Now save cleanly without changing selection -> must confirm True
        outcomes.clear()
        ctrl.set_current_roi((20, 20, 60, 40))
        ctrl.save_new_reference_async(
            "teste ok",
            SamplePolarity.POSITIVE,
            on_completed=lambda ok, msg: outcomes.append((ok, msg)),
        )
        deadline = time.monotonic() + 2.0
        while not outcomes and time.monotonic() < deadline:
            while not ui_q.empty():
                ui_q.get_nowait()()
            time.sleep(0.02)
        assert outcomes and outcomes[0][0] is True
    finally:
        ctrl.shutdown()


def test_z7_03_global_rarities_without_spatial_alignment_do_not_open_dropdown() -> None:
    # Two rarities detected far away from selector_box without options_box -> NOT open!
    res = GameStateDetector._inspect_rarity_state(
        {
            "forge.rarity_selector": _det("forge.rarity_selector", BoundingBox(100, 100, 120, 30)),
            "rarity.legendary": _det("rarity.legendary", BoundingBox(600, 50, 90, 24)),
            "rarity.mythic": _det("rarity.mythic", BoundingBox(600, 90, 90, 24)),
        },
        "rarity.mythic",
    )
    assert res.state == RaritySelectorState.INCONCLUSIVE

    # Consecutive rarity switch: legendary selected inside selector_box -> DESIRED_SELECTED for legendary,
    # NOT selected for mythic
    res_leg = GameStateDetector._inspect_rarity_state(
        {
            "forge.rarity_selector": _det("forge.rarity_selector", BoundingBox(100, 100, 120, 30)),
            "rarity.legendary": _det("rarity.legendary", BoundingBox(105, 103, 90, 24)),
        },
        "rarity.legendary",
    )
    assert res_leg.state == RaritySelectorState.DESIRED_SELECTED

    res_myth = GameStateDetector._inspect_rarity_state(
        {
            "forge.rarity_selector": _det("forge.rarity_selector", BoundingBox(100, 100, 120, 30)),
            "rarity.legendary": _det("rarity.legendary", BoundingBox(105, 103, 90, 24)),
        },
        "rarity.mythic",
    )
    assert res_myth.state != RaritySelectorState.DESIRED_SELECTED


def test_z7_04_capture_rejects_geometry_change_and_post_validation_failure() -> None:
    ident = WindowIdentity(hwnd=55, pid=77, process_name="IsekaiWaifuOverlord.exe")
    w1 = WindowInfo(
        identity=ident,
        title="IsekaiWaifuOverlord",
        geometry=WindowGeometry(0, 0, 200, 150, 0, 0, 200, 150),
        state=WindowState(is_visible=True, is_minimized=False, is_foreground=True),
        monitor=MonitorInfo(1, 0, 0, 1920, 1080, 96, 1.0, True),
        updated_at=datetime.now(),
    )
    w2_moved = WindowInfo(
        identity=ident,
        title="IsekaiWaifuOverlord",
        geometry=WindowGeometry(50, 50, 200, 150, 50, 50, 250, 200),
        state=WindowState(is_visible=True, is_minimized=False, is_foreground=True),
        monitor=MonitorInfo(1, 0, 0, 1920, 1080, 96, 1.0, True),
        updated_at=datetime.now(),
    )

    class _MovingBackend:
        def __init__(self, fail_second: bool = False) -> None:
            self.calls = 0
            self.fail_second = fail_second

        def enumerate_windows(self):
            return [w1]

        def inspect_hwnd(self, _hwnd: int):
            self.calls += 1
            if self.calls == 1:
                return w1
            if self.fail_second:
                raise WindowUnavailableError("Janela fechada")
            return w2_moved

        def get_virtual_screen_bounds(self):
            return (0, 0, 1920, 1080)

    class _FakeMss:
        def grab_bgra(self, _reg):
            return np.full((150, 200, 4), 120, dtype=np.uint8)

    svc = ScreenCaptureService(backend=_FakeMss())  # type: ignore[arg-type]
    wm_moved = WindowManager(backend=_MovingBackend(fail_second=False))  # type: ignore[arg-type]
    with pytest.raises(CaptureBackendError, match="geometria"):
        svc.capture_window(wm_moved, ident)

    wm_lost = WindowManager(backend=_MovingBackend(fail_second=True))  # type: ignore[arg-type]
    with pytest.raises(CaptureBackendError, match="revalidar"):
        svc.capture_window(wm_lost, ident)
