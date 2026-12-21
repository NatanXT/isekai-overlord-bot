"""Unit tests for ForgeWorkflowEngine and assess_forge_readiness."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import numpy as np

from isekai_bot.automation.action_executor import ActionExecutor
from isekai_bot.automation.click_validation import ClickValidationContext, ClickValidator
from isekai_bot.automation.forge_workflow import ForgeWorkflowEngine, assess_forge_readiness
from isekai_bot.automation.input_adapter import InputAdapter, SimulatedInputBackend
from isekai_bot.automation.models import ExecutionMode, WorkflowState
from isekai_bot.core.paths import AppPaths, ensure_directories, resolve_app_paths
from isekai_bot.platform.windows.window_models import (
    MonitorInfo,
    WindowGeometry,
    WindowIdentity,
    WindowInfo,
    WindowState,
)
from isekai_bot.safety.automation_guard import AutomationAuthorization, AutomationGuard
from isekai_bot.safety.emergency_stop import EmergencyStopController
from isekai_bot.vision.calibration.calibration_service import (
    CalibrationService,
    compute_image_source_id,
)
from isekai_bot.vision.recognition.models import (
    BoundingBox,
    ElementRecognitionResult,
    GameScreenState,
    GameStateSnapshot,
    HammerRecognitionResult,
    RarityRecognitionResult,
    RaritySelectorState,
    RecognitionStatus,
)
from isekai_bot.vision.recognition.recognition_service import RecognitionService


def _make_paths(root: Path) -> AppPaths:
    paths = resolve_app_paths(bootstrap_dir=root / "bootstrap", data_root=root / "data")
    ensure_directories(paths)
    return paths


def _win() -> WindowInfo:
    return WindowInfo(
        identity=WindowIdentity(
            hwnd=1001,
            pid=2002,
            process_name="IsekaiWaifuOverlord.exe",
            executable_path=None,
            class_name="Unity",
            process_created_at=111,
            session_id="s1",
        ),
        title="IsekaiWaifuOverlord",
        geometry=WindowGeometry(0, 0, 800, 600, 0, 0, 800, 600),
        state=WindowState(True, False, True, True),
        monitor=MonitorInfo("D1", 0, 0, 1920, 1080, 1920, 1080, True, 96, 100),
        updated_at=datetime.now(),
    )


class _StubWM:
    def __init__(self, win: WindowInfo) -> None:
        self.win = win

    def refresh_window(self, _identity: WindowIdentity) -> WindowInfo:
        return self.win

    def get_virtual_screen_bounds(self) -> tuple[int, int, int, int]:
        return (0, 0, 1920, 1080)

    def is_point_in_target_window(self, _sx: int, _sy: int, _hwnd: int) -> bool:
        return True


def _det(eid: str) -> ElementRecognitionResult:
    return ElementRecognitionResult(
        element_id=eid,
        friendly_name=eid,
        status=RecognitionStatus.DETECTED,
        detected_box=BoundingBox(50, 50, 40, 20),
        score=0.95,
    )


class _ScriptedDetector:
    def __init__(self, snapshots: list[GameStateSnapshot]) -> None:
        self._snaps = list(snapshots)
        self._idx = 0

    def detect_state(self, **_kwargs) -> GameStateSnapshot:
        snap = self._snaps[min(self._idx, len(self._snaps) - 1)]
        self._idx += 1
        return snap


def test_assess_forge_readiness_separates_open_auto_from_full_forge(tmp_path: Path) -> None:
    paths = _make_paths(tmp_path)
    cal = CalibrationService(paths)
    profile = cal.create_profile("Readiness", "", None)
    img = np.random.default_rng(1).integers(40, 220, size=(240, 320, 3), dtype=np.uint8)
    cal.save_new_reference(
        profile, "forge.auto_button", img, 10, 10, 40, 20, compute_image_source_id(img)
    )
    cal.save_new_reference(
        profile, "forge.auto_dialog", img, 20, 20, 80, 80, compute_image_source_id(img)
    )

    rec = RecognitionService(paths.calibration_templates_dir, cal.catalog)
    rep = assess_forge_readiness(profile, rec, desired_rarity_id="rarity.legendary")
    assert rep.test_open_auto_ready is True
    assert rep.single_forge_ready is False


def test_workflow_test_open_auto_and_single_forge_run_with_simulated_backend() -> None:
    _ = ClickValidationContext
    win = _win()
    wm = _StubWM(win)
    estop = EmergencyStopController()
    guard = AutomationGuard(estop)
    sim = SimulatedInputBackend()
    real_mock = SimulatedInputBackend()
    real_mock.is_simulation = False
    executor = ActionExecutor(ClickValidator(guard), InputAdapter(sim, real_mock))

    from isekai_bot.vision.calibration.models import CalibrationProfile

    prof = CalibrationProfile(
        profile_id="p1",
        name="P1",
        description="",
        game_process_name="IsekaiWaifuOverlord.exe",
        game_window_title="IsekaiWaifuOverlord",
        client_width=800,
        client_height=600,
        aspect_ratio="4:3",
        dpi=96,
        display_scale=100,
        language="pt-BR",
        created_at="2026-12-19T00:00:00",
        updated_at="2026-12-19T00:00:00",
    )

    dummy_frame = np.zeros((600, 800, 3), dtype=np.uint8)

    # 1. TEST_OPEN_AUTO succeeds in 1 click
    s_idle = GameStateSnapshot(
        state=GameScreenState.FORGE_IDLE,
        reason="idle",
        session_id="s1",
        frame_id="f1",
        frame_width=800,
        frame_height=600,
        compatibility_status="COMPATIBLE",
        element_results={"forge.auto_button": _det("forge.auto_button")},
    )
    s_menu_sel = GameStateSnapshot(
        state=GameScreenState.AUTO_FORGE_MENU,
        reason="menu",
        session_id="s1",
        frame_id="f2",
        frame_width=800,
        frame_height=600,
        compatibility_status="COMPATIBLE",
        element_results={
            "forge.auto_dialog": _det("forge.auto_dialog"),
            "forge.hammer_max_button": _det("forge.hammer_max_button"),
            "forge.start_button": _det("forge.start_button"),
        },
        rarity_result=RarityRecognitionResult(
            state=RaritySelectorState.DESIRED_SELECTED,
            desired_rarity_id="rarity.legendary",
            desired_rarity_label="Lendário",
        ),
        hammer_result=HammerRecognitionResult(None, True, False, None, "ok"),
    )

    wf_auto = ForgeWorkflowEngine(
        detector=_ScriptedDetector([s_idle, s_menu_sel]),  # type: ignore[arg-type]
        executor=executor,
        window_manager=wm,  # type: ignore[arg-type]
        emergency_stop=estop,
        capture_with_reason_fn=lambda: (dummy_frame, None, "s1"),
        get_window_fn=lambda: win,
        stabilization_delay_s=0.05,
    )
    prog_auto = wf_auto.run(
        prof,
        AutomationAuthorization(
            mode=ExecutionMode.TEST_OPEN_AUTO,
            real_execution_authorized=True,
            terms_confirmed=True,
            authorized_profile_id="p1",
        ),
    )
    assert prog_auto.state == WorkflowState.COMPLETED
    assert len(real_mock.clicks) == 1

    # 2. SINGLE_FORGE_RUN: open auto -> rarity selected -> max hammers -> start -> equipment_found
    real_mock.clicks.clear()
    s_started = GameStateSnapshot(
        state=GameScreenState.EQUIPMENT_FOUND,
        reason="started",
        session_id="s1",
        frame_id="f3",
        frame_width=800,
        frame_height=600,
        compatibility_status="COMPATIBLE",
    )
    wf_full = ForgeWorkflowEngine(
        detector=_ScriptedDetector([s_idle, s_menu_sel, s_menu_sel, s_menu_sel, s_started]),  # type: ignore[arg-type]
        executor=executor,
        window_manager=wm,  # type: ignore[arg-type]
        emergency_stop=estop,
        capture_with_reason_fn=lambda: (dummy_frame, None, "s1"),
        get_window_fn=lambda: win,
        stabilization_delay_s=0.05,
    )
    prog_full = wf_full.run(
        prof,
        AutomationAuthorization(
            mode=ExecutionMode.SINGLE_FORGE_RUN,
            real_execution_authorized=True,
            terms_confirmed=True,
            hammer_consumption_authorized=True,
            authorized_profile_id="p1",
            authorized_rarity_id="rarity.legendary",
        ),
        desired_rarity_id="rarity.legendary",
        auto_confirm_hammers_for_test=True,
    )
    assert prog_full.state == WorkflowState.COMPLETED
    assert len(real_mock.clicks) == 3  # OPEN_AUTO + SELECT_MAX_HAMMERS + START_FORGE

    # 3. Inconclusive after START_FORGE -> PAUSED, never clicks START_FORGE twice
    real_mock.clicks.clear()
    wf_inconc = ForgeWorkflowEngine(
        detector=_ScriptedDetector([s_menu_sel, s_menu_sel, s_menu_sel]),  # type: ignore[arg-type]
        executor=executor,
        window_manager=wm,  # type: ignore[arg-type]
        emergency_stop=estop,
        capture_with_reason_fn=lambda: (dummy_frame, None, "s1"),
        get_window_fn=lambda: win,
        stabilization_delay_s=0.05,
    )
    prog_inconc = wf_inconc.run(
        prof,
        AutomationAuthorization(
            mode=ExecutionMode.SINGLE_FORGE_RUN,
            real_execution_authorized=True,
            terms_confirmed=True,
            hammer_consumption_authorized=True,
            authorized_profile_id="p1",
            authorized_rarity_id="rarity.legendary",
        ),
        desired_rarity_id="rarity.legendary",
        auto_confirm_hammers_for_test=True,
    )
    assert prog_inconc.state == WorkflowState.PAUSED
    assert len(real_mock.clicks) == 2  # SELECT_MAX_HAMMERS + 1 START_FORGE (never retried!)
