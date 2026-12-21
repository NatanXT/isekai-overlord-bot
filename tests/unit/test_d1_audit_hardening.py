"""Comprehensive regression tests for R0.1.0-D.1 audit findings."""

from __future__ import annotations

import threading
import time
from datetime import datetime
from unittest.mock import patch

import numpy as np
import pytest

from isekai_bot.automation.action_executor import ActionExecutor
from isekai_bot.automation.click_validation import ClickValidationContext, ClickValidator
from isekai_bot.automation.forge_workflow import ForgeWorkflowEngine
from isekai_bot.automation.input_adapter import InputAdapter, SimulatedInputBackend
from isekai_bot.automation.models import (
    AutomationActionRequest,
    AutomationActionType,
    ExecutionMode,
    StepStatus,
    WorkflowState,
)
from isekai_bot.core.exceptions import SafetyGuardError
from isekai_bot.platform.windows.input_backend import WindowsInputBackend
from isekai_bot.platform.windows.window_models import (
    MonitorInfo,
    WindowGeometry,
    WindowIdentity,
    WindowInfo,
    WindowState,
)
from isekai_bot.safety.automation_guard import AutomationAuthorization, AutomationGuard
from isekai_bot.safety.emergency_stop import EmergencyStopController
from isekai_bot.vision.calibration.models import CalibrationProfile
from isekai_bot.vision.recognition.game_state_detector import GameStateDetector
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


def _win(
    hwnd: int = 1001,
    session_id: str = "sess1",
    foreground: bool = True,
    left: int = 100,
    top: int = 50,
    dpi: int = 96,
) -> WindowInfo:
    return WindowInfo(
        identity=WindowIdentity(
            hwnd=hwnd,
            pid=2002,
            process_name="IsekaiWaifuOverlord.exe",
            executable_path=None,
            class_name="UnityWndClass",
            process_created_at=111,
            session_id=session_id,
        ),
        title="IsekaiWaifuOverlord",
        geometry=WindowGeometry(left, top, 800, 600, left, top, 800, 600),
        state=WindowState(
            is_visible=True, is_minimized=False, is_foreground=foreground, is_valid=True
        ),
        monitor=MonitorInfo("D1", 0, 0, 1920, 1080, 1920, 1080, True, dpi, 100),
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


def _profile(updated_at: str = "2026-12-19T00:00:00") -> CalibrationProfile:
    return CalibrationProfile(
        profile_id="prof_1",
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
        updated_at=updated_at,
    )


def _snap(
    state: GameScreenState = GameScreenState.FORGE_IDLE,
    session_id: str = "sess1",
) -> GameStateSnapshot:
    return GameStateSnapshot(
        state=state,
        reason="ok",
        session_id=session_id,
        frame_id="frm1",
        frame_width=800,
        frame_height=600,
        is_compatible=True,
        compatibility_status="COMPATIBLE",
    )


def _req(
    action_id: str = "a1",
    action_type: AutomationActionType = AutomationActionType.OPEN_AUTO,
    target_element_id: str = "forge.auto_button",
    cx: int = 120,
    cy: int = 220,
    session_id: str = "sess1",
    expected_state: str = "FORGE_IDLE",
    frame_left: int | None = 100,
    frame_dpi: int | None = 96,
) -> AutomationActionRequest:
    return AutomationActionRequest(
        action_id=action_id,
        action_type=action_type,
        target_element_id=target_element_id,
        client_x=cx,
        client_y=cy,
        session_id=session_id,
        frame_id="frm1",
        frame_captured_monotonic=time.monotonic(),
        profile_id="prof_1",
        profile_revision="2026-12-19T00:00:00",
        expected_state=expected_state,
        preconditions=("ok",),
        expected_postcondition="next",
        justification="test",
        frame_client_left=frame_left,
        frame_client_top=50,
        frame_monitor_name="D1",
        frame_dpi=frame_dpi,
    )


def _el(element_id: str = "forge.auto_button") -> ElementRecognitionResult:
    return ElementRecognitionResult(
        element_id=element_id,
        friendly_name=element_id,
        status=RecognitionStatus.DETECTED,
        detected_box=BoundingBox(100, 200, 40, 40),
        score=0.95,
        session_id="sess1",
        frame_id="frm1",
    )


def test_click_validator_blocks_all_four_audit_scenarios_and_geometry_changes() -> None:
    estop = EmergencyStopController()
    validator = ClickValidator(AutomationGuard(estop))
    prof = _profile()
    win = _win()
    wm = _StubWM(win)
    auth = AutomationAuthorization(
        mode=ExecutionMode.SINGLE_FORGE_RUN,
        real_execution_authorized=True,
        terms_confirmed=True,
        hammer_consumption_authorized=True,
        authorized_profile_id="prof_1",
        authorized_rarity_id="rarity.legendary",
        authorized_session_id="sess1",
        authorized_hwnd=1001,
        authorized_pid=2002,
    )

    # 1. Coord inside window (50, 50) but OUTSIDE recognized bounding box (100,200,40,40)
    with pytest.raises(SafetyGuardError, match="bounding box"):
        validator.validate_and_resolve(
            _req(cx=50, cy=50),
            ClickValidationContext(auth, False, win.identity, wm, prof, _snap(), _el()),  # type: ignore[arg-type]
        )

    # 2. Capture/request session differs from authorized window session
    with pytest.raises(SafetyGuardError, match="Sessão"):
        validator.validate_and_resolve(
            _req(session_id="sess_other"),
            ClickValidationContext(
                auth, False, win.identity, wm, prof, _snap(session_id="sess_other"), _el()
            ),  # type: ignore[arg-type]
        )

    # 3. Recognized element_id differs from requested target_element_id
    with pytest.raises(SafetyGuardError, match="Identidade do elemento"):
        validator.validate_and_resolve(
            _req(target_element_id="forge.auto_button"),
            ClickValidationContext(
                auth, False, win.identity, wm, prof, _snap(), _el("forge.start_button")
            ),  # type: ignore[arg-type]
        )

    # 4. Visual state differs from expected state for action
    with pytest.raises(SafetyGuardError, match="incompatível"):
        validator.validate_and_resolve(
            _req(action_type=AutomationActionType.OPEN_AUTO, expected_state="AUTO_FORGE_MENU"),
            ClickValidationContext(
                auth, False, win.identity, wm, prof, _snap(GameScreenState.AUTO_FORGE_MENU), _el()
            ),  # type: ignore[arg-type]
        )

    # 5. Reconnection (HWND changed), profile changed, window moved, DPI changed, rarity mismatch
    with pytest.raises(SafetyGuardError, match="HWND"):
        validator.validate_and_resolve(
            _req(),
            ClickValidationContext(
                auth,
                False,
                _win(hwnd=9999).identity,
                _StubWM(_win(hwnd=9999)),
                prof,
                _snap(),
                _el(),
            ),  # type: ignore[arg-type]
        )
    with pytest.raises(SafetyGuardError, match="Perfil"):
        validator.validate_and_resolve(
            _req(),
            ClickValidationContext(
                auth, False, win.identity, wm, _profile("2026-12-19T01:00:00"), _snap(), _el()
            ),  # type: ignore[arg-type]
        )
    with pytest.raises(SafetyGuardError, match="Posição"):
        validator.validate_and_resolve(
            _req(frame_left=100),
            ClickValidationContext(
                auth, False, win.identity, _StubWM(_win(left=250)), prof, _snap(), _el()
            ),  # type: ignore[arg-type]
        )
    with pytest.raises(SafetyGuardError, match="DPI|REVIEW_REQUIRED"):
        validator.validate_and_resolve(
            _req(frame_dpi=96),
            ClickValidationContext(
                auth, False, win.identity, _StubWM(_win(dpi=120)), prof, _snap(), _el()
            ),  # type: ignore[arg-type]
        )
    with pytest.raises(SafetyGuardError, match="autorizada"):
        validator.validate_and_resolve(
            _req(
                action_type=AutomationActionType.SELECT_RARITY,
                target_element_id="rarity.mythic",
                expected_state="AUTO_FORGE_MENU",
            ),
            ClickValidationContext(
                auth,
                False,
                win.identity,
                wm,
                prof,
                _snap(GameScreenState.AUTO_FORGE_MENU),
                _el("rarity.mythic"),
            ),  # type: ignore[arg-type]
        )


def test_contextual_rarity_rejects_match_outside_selector() -> None:
    results = {
        "forge.rarity_selector": ElementRecognitionResult(
            "forge.rarity_selector",
            "Seletor",
            RecognitionStatus.DETECTED,
            detected_box=BoundingBox(100, 100, 80, 30),
        ),
        "rarity.legendary": ElementRecognitionResult(
            "rarity.legendary",
            "Lendário",
            RecognitionStatus.DETECTED,
            detected_box=BoundingBox(400, 400, 60, 20),
        ),
    }
    res = GameStateDetector._inspect_rarity_state(results, "rarity.legendary")
    assert res.state == RaritySelectorState.INCONCLUSIVE


def test_wait_for_game_focus_transitions_timeout_and_estop() -> None:
    win_bg = _win(foreground=False)
    win_fg = _win(foreground=True)
    wm = _StubWM(win_bg)
    estop = EmergencyStopController()
    guard = AutomationGuard(estop)
    sim = SimulatedInputBackend()
    real_mock = SimulatedInputBackend()
    real_mock.is_simulation = False
    executor = ActionExecutor(ClickValidator(guard), InputAdapter(sim, real_mock))
    prof = _profile()
    dummy_frame = np.zeros((600, 800, 3), dtype=np.uint8)

    # 1. Timeout when window never gains focus
    wf_to = ForgeWorkflowEngine(
        detector=None,  # type: ignore[arg-type]
        executor=executor,
        window_manager=wm,  # type: ignore[arg-type]
        emergency_stop=estop,
        capture_with_reason_fn=lambda: (dummy_frame, None, "sess1"),
        get_window_fn=lambda: win_bg,
        focus_wait_timeout_s=0.5,
    )
    states_seen: list[WorkflowState] = []
    wf_to._on_progress = lambda p: states_seen.append(p.state)
    prog_to = wf_to.run(
        prof,
        AutomationAuthorization(
            mode=ExecutionMode.TEST_OPEN_AUTO,
            real_execution_authorized=True,
            terms_confirmed=True,
            authorized_profile_id="prof_1",
            authorized_session_id="sess1",
        ),
    )
    assert WorkflowState.WAITING_FOR_GAME_FOCUS in states_seen
    assert prog_to.state == WorkflowState.TIMEOUT
    assert len(real_mock.clicks) == 0

    # 2. Emergency stop during focus wait
    estop2 = EmergencyStopController()
    wf_es = ForgeWorkflowEngine(
        detector=None,  # type: ignore[arg-type]
        executor=executor,
        window_manager=wm,  # type: ignore[arg-type]
        emergency_stop=estop2,
        capture_with_reason_fn=lambda: (dummy_frame, None, "sess1"),
        get_window_fn=lambda: win_bg,
        focus_wait_timeout_s=2.0,
    )
    threading.Timer(0.15, lambda: estop2.trigger("F8")).start()
    prog_es = wf_es.run(
        prof,
        AutomationAuthorization(
            mode=ExecutionMode.TEST_OPEN_AUTO,
            real_execution_authorized=True,
            terms_confirmed=True,
            authorized_profile_id="prof_1",
            authorized_session_id="sess1",
        ),
    )
    assert prog_es.state == WorkflowState.STOPPED

    # 3. Focus gained -> proceeds to open Auto without forcing foreground
    class _Det:
        def __init__(self) -> None:
            self.i = 0

        def detect_state(self, **_kw) -> GameStateSnapshot:
            self.i += 1
            if self.i == 1:
                return GameStateSnapshot(
                    GameScreenState.FORGE_IDLE,
                    "idle",
                    "sess1",
                    "frm1",
                    800,
                    600,
                    element_results={"forge.auto_button": _el()},
                    compatibility_status="COMPATIBLE",
                )
            return GameStateSnapshot(
                GameScreenState.AUTO_FORGE_MENU,
                "menu",
                "sess1",
                "frm2",
                800,
                600,
                compatibility_status="COMPATIBLE",
            )

    wm_switch = _StubWM(win_bg)
    threading.Timer(0.2, lambda: setattr(wm_switch, "win", win_fg)).start()
    wf_ok = ForgeWorkflowEngine(
        detector=_Det(),  # type: ignore[arg-type]
        executor=executor,
        window_manager=wm_switch,  # type: ignore[arg-type]
        emergency_stop=estop,
        capture_with_reason_fn=lambda: (dummy_frame, None, "sess1"),
        get_window_fn=lambda: wm_switch.win,
        stabilization_delay_s=0.05,
        focus_wait_timeout_s=2.0,
    )
    prog_ok = wf_ok.run(
        prof,
        AutomationAuthorization(
            mode=ExecutionMode.TEST_OPEN_AUTO,
            real_execution_authorized=True,
            terms_confirmed=True,
            authorized_profile_id="prof_1",
            authorized_session_id="sess1",
        ),
    )
    assert prog_ok.state == WorkflowState.COMPLETED
    assert len(real_mock.clicks) == 1


def test_start_forge_inconclusive_on_loading_and_no_resources_blocks() -> None:
    win = _win()
    wm = _StubWM(win)
    estop = EmergencyStopController()
    guard = AutomationGuard(estop)
    sim = SimulatedInputBackend()
    real_mock = SimulatedInputBackend()
    real_mock.is_simulation = False
    executor = ActionExecutor(ClickValidator(guard), InputAdapter(sim, real_mock))
    prof = _profile()
    dummy_frame = np.zeros((600, 800, 3), dtype=np.uint8)

    s_menu = GameStateSnapshot(
        state=GameScreenState.AUTO_FORGE_MENU,
        reason="menu",
        session_id="sess1",
        frame_id="frm1",
        frame_width=800,
        frame_height=600,
        compatibility_status="COMPATIBLE",
        element_results={
            "forge.hammer_max_button": _el("forge.hammer_max_button"),
            "forge.start_button": _el("forge.start_button"),
        },
        rarity_result=RarityRecognitionResult(
            RaritySelectorState.DESIRED_SELECTED, "rarity.legendary", "Lendário"
        ),
        hammer_result=HammerRecognitionResult(None, True, False, None, "ok"),
    )
    s_loading = GameStateSnapshot(
        state=GameScreenState.LOADING,
        reason="loading",
        session_id="sess1",
        frame_id="frm1",
        frame_width=800,
        frame_height=600,
        compatibility_status="COMPATIBLE",
    )

    class _Seq:
        def __init__(self, items: list[GameStateSnapshot]) -> None:
            self.items = items
            self.idx = 0

        def detect_state(self, **_kw) -> GameStateSnapshot:
            it = self.items[min(self.idx, len(self.items) - 1)]
            self.idx += 1
            return it

    wf = ForgeWorkflowEngine(
        detector=_Seq([s_menu, s_menu, s_menu, s_loading]),  # type: ignore[arg-type]
        executor=executor,
        window_manager=wm,  # type: ignore[arg-type]
        emergency_stop=estop,
        capture_with_reason_fn=lambda: (dummy_frame, None, "sess1"),
        get_window_fn=lambda: win,
        stabilization_delay_s=0.05,
    )
    prog = wf.run(
        prof,
        AutomationAuthorization(
            mode=ExecutionMode.SINGLE_FORGE_RUN,
            real_execution_authorized=True,
            terms_confirmed=True,
            hammer_consumption_authorized=True,
            authorized_profile_id="prof_1",
            authorized_rarity_id="rarity.legendary",
            authorized_session_id="sess1",
        ),
        desired_rarity_id="rarity.legendary",
        auto_confirm_hammers_for_test=True,
    )
    assert prog.state == WorkflowState.PAUSED
    assert prog.steps["confirm_started"] == StepStatus.INCONCLUSIVE
    assert len(real_mock.clicks) == 2  # MAX + 1 START_FORGE only


def test_sendinput_partial_failure_releases_left_button() -> None:
    wb = WindowsInputBackend(enabled=True)
    calls: list[int] = []

    def _fake_send(count: int, *_args) -> int:
        calls.append(count)
        return 2 if count == 3 else 1

    with (
        patch("ctypes.windll.user32.GetSystemMetrics", side_effect=[0, 0, 1920, 1080]),
        patch("ctypes.windll.user32.SendInput", side_effect=_fake_send),
        pytest.raises(SafetyGuardError, match="2/3"),
    ):
        wb.click_at(100, 100)
    assert calls == [3, 1]
