"""End-to-end integration test from synthetic BGR pixels through recognition, decision, and simulated execution."""

from __future__ import annotations

import time
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np

from isekai_bot.automation.action_executor import ActionExecutor
from isekai_bot.automation.click_validation import ClickValidationContext, ClickValidator
from isekai_bot.automation.input_adapter import InputAdapter, SimulatedInputBackend
from isekai_bot.automation.models import (
    ActionExecutionStatus,
    AutomationActionRequest,
    AutomationActionType,
    ExecutionMode,
)
from isekai_bot.core.paths import ensure_directories, resolve_app_paths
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
from isekai_bot.vision.recognition.color_analyzer import ColorAnalyzer
from isekai_bot.vision.recognition.decision_engine import DecisionEngine
from isekai_bot.vision.recognition.game_state_detector import GameStateDetector
from isekai_bot.vision.recognition.recognition_service import RecognitionService


class _StubWM:
    def __init__(self, win: WindowInfo) -> None:
        self.win = win

    def refresh_window(self, _identity: WindowIdentity) -> WindowInfo:
        return self.win

    def get_virtual_screen_bounds(self) -> tuple[int, int, int, int]:
        return (0, 0, 1920, 1080)

    def is_point_in_target_window(self, _sx: int, _sy: int, _hwnd: int) -> bool:
        return True


def test_e2e_synthetic_pixel_pipeline_simulates_auto_button_click(tmp_path: Path) -> None:
    paths = resolve_app_paths(bootstrap_dir=tmp_path / "b", data_root=tmp_path / "d")
    ensure_directories(paths)

    scene = np.full((300, 400, 3), 25, dtype=np.uint8)
    cv2.rectangle(scene, (40, 40), (140, 90), (40, 180, 220), -1)
    cv2.putText(scene, "AUTO", (52, 72), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (10, 10, 10), 2)

    cal = CalibrationService(paths)
    profile = cal.create_profile("E2E", client_width=400, client_height=300)
    src_id = compute_image_source_id(scene)
    cal.save_new_reference(profile, "forge.auto_button", scene, 40, 40, 100, 50, src_id)

    rec = RecognitionService(paths.calibration_templates_dir, cal.catalog)
    detector = GameStateDetector(rec, ColorAnalyzer())
    snap = detector.detect_state(scene, profile, session_id="s1", frame_id="f_e2e")
    assert snap.element_results["forge.auto_button"].detected_box is not None

    decision = DecisionEngine().decide(snap)
    assert decision.action.value in ("PROPOSE_OPEN_AUTO", "WAIT", "PAUSE")

    box = snap.element_results["forge.auto_button"].detected_box
    cx, cy = box.center
    win = WindowInfo(
        identity=WindowIdentity(
            hwnd=100,
            pid=200,
            process_name="IsekaiWaifuOverlord.exe",
            executable_path=None,
            class_name="Unity",
            process_created_at=1,
            session_id=snap.session_id,
        ),
        title="IsekaiWaifuOverlord",
        geometry=WindowGeometry(0, 0, 400, 300, 0, 0, 400, 300),
        state=WindowState(True, False, True, True),
        monitor=MonitorInfo("D1", 0, 0, 1920, 1080, 1920, 1080, True, 96, 100),
        updated_at=datetime.now(),
    )
    wm = _StubWM(win)
    estop = EmergencyStopController()
    sim = SimulatedInputBackend()
    executor = ActionExecutor(
        validator=ClickValidator(AutomationGuard(estop)),
        input_adapter=InputAdapter(sim),
    )
    auth = AutomationAuthorization(
        mode=ExecutionMode.SIMULATION,
        authorized_profile_id=profile.profile_id,
        authorized_session_id=snap.session_id,
        authorized_hwnd=100,
        authorized_pid=200,
    )
    from dataclasses import replace

    el = replace(
        snap.element_results["forge.auto_button"],
        session_id=snap.session_id,
        frame_id=snap.frame_id,
    )
    req = AutomationActionRequest(
        action_id="e2e_1",
        action_type=AutomationActionType.OPEN_AUTO,
        target_element_id="forge.auto_button",
        client_x=cx,
        client_y=cy,
        session_id=snap.session_id,
        frame_id=snap.frame_id,
        frame_captured_monotonic=time.monotonic(),
        profile_id=profile.profile_id,
        profile_revision=profile.updated_at,
        expected_state=snap.state.value,
        preconditions=("state=FORGE_IDLE",),
        expected_postcondition="Menu aberto.",
        justification="E2E test",
        frame_client_left=0,
        frame_client_top=0,
    )
    ctx = ClickValidationContext(
        auth=auth,
        is_paused=False,
        expected_identity=win.identity,
        window_manager=wm,  # type: ignore[arg-type]
        profile=profile,
        snapshot=snap,
        element_result=el,
        is_real_backend=False,
    )
    res = executor.execute(req, ctx)
    assert res.status == ActionExecutionStatus.SIMULATED
    assert len(sim.clicks) == 1

    # Full simulated equipment evaluation (EQUIP_ITEM & SELL_ITEM) via ForgeWorkflowEngine
    from isekai_bot.automation.forge_workflow import ForgeWorkflowEngine
    from isekai_bot.automation.models import EquipmentPolicy, WorkflowState
    from isekai_bot.vision.recognition.models import (
        ArrowClassification,
        GameScreenState,
        GameStateSnapshot,
        IndicatorAnalysisResult,
    )

    comp_up = GameStateSnapshot(
        state=GameScreenState.EQUIPMENT_COMPARISON,
        reason="comp",
        session_id=snap.session_id,
        frame_id="f_up",
        frame_width=400,
        frame_height=300,
        element_results={
            "equipment.comparison_indicator_region": replace(
                snap.element_results["forge.auto_button"],
                element_id="equipment.comparison_indicator_region",
                session_id=snap.session_id,
                frame_id="f_up",
            ),
            "equipment.equip_button": replace(
                snap.element_results["forge.auto_button"],
                element_id="equipment.equip_button",
                session_id=snap.session_id,
                frame_id="f_up",
            ),
        },
        indicator_result=IndicatorAnalysisResult(
            ArrowClassification.UPGRADE, 0.4, 0.0, 0.9, 0.0, "Seta verde", region_used=box
        ),
    )
    idle_after = GameStateSnapshot(
        state=GameScreenState.FORGE_IDLE,
        reason="idle",
        session_id="s1",
        frame_id="f_idle",
        frame_width=400,
        frame_height=300,
    )

    class _Seq:
        def __init__(self, items):
            self.items = items
            self.i = 0

        def detect_state(self, **_kw):
            it = self.items[min(self.i, len(self.items) - 1)]
            self.i += 1
            return it

    wf = ForgeWorkflowEngine(
        detector=_Seq([comp_up, comp_up, idle_after]),  # type: ignore[arg-type]
        executor=executor,
        window_manager=wm,  # type: ignore[arg-type]
        emergency_stop=estop,
        capture_with_reason_fn=lambda: (scene, "f_up", ""),
        get_window_fn=lambda: win,
        stabilization_delay_s=0.01,
    )
    auth_eq = AutomationAuthorization(
        mode=ExecutionMode.SIMULATION,
        authorized_profile_id=profile.profile_id,
        authorized_session_id=snap.session_id,
        equipment_policy=EquipmentPolicy.FULL_MANAGEMENT,
        equip_authorized=True,
        sell_authorized=True,
    )
    st, _msg, _rec, eq_inc, sold_inc, _w = wf.evaluate_and_handle_equipment(profile, auth_eq)
    assert st == WorkflowState.COMPLETED
    assert eq_inc == 1 and sold_inc == 0
