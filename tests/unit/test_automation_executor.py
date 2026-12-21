"""Unit tests for ClickValidator, ActionExecutor, AutomationGuard, and InputBackend."""

from __future__ import annotations

import time
from datetime import datetime
from pathlib import Path

from isekai_bot.automation.action_executor import ActionExecutor
from isekai_bot.automation.click_validation import ClickValidationContext, ClickValidator
from isekai_bot.automation.input_adapter import InputAdapter, SimulatedInputBackend
from isekai_bot.automation.models import (
    ActionExecutionStatus,
    AutomationActionRequest,
    AutomationActionType,
    ExecutionMode,
)
from isekai_bot.platform.windows.input_backend import (
    WindowsInputBackend,
    compute_absolute_virtual_coords,
)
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
from isekai_bot.vision.recognition.models import (
    BoundingBox,
    ElementRecognitionResult,
    GameScreenState,
    GameStateSnapshot,
    RecognitionStatus,
)


def _win(
    minimized: bool = False,
    foreground: bool = True,
    width: int = 800,
    height: int = 600,
) -> WindowInfo:
    return WindowInfo(
        identity=WindowIdentity(
            hwnd=1001,
            pid=2002,
            process_name="IsekaiWaifuOverlord.exe",
            executable_path=None,
            class_name="UnityWndClass",
            process_created_at=111,
            session_id="sess1",
        ),
        title="IsekaiWaifuOverlord",
        geometry=WindowGeometry(100, 50, width, height, 100, 50, width, height),
        state=WindowState(
            is_visible=True,
            is_minimized=minimized,
            is_foreground=foreground,
            is_valid=True,
        ),
        monitor=MonitorInfo("D1", 0, 0, 1920, 1080, 1920, 1080, True, 96, 100),
        updated_at=datetime.now(),
    )


class _StubWM:
    def __init__(self, win: WindowInfo, occluded: bool = False) -> None:
        self.win = win
        self.occluded = occluded

    def refresh_window(self, _identity: WindowIdentity) -> WindowInfo:
        return self.win

    def get_virtual_screen_bounds(self) -> tuple[int, int, int, int]:
        return (0, 0, 1920, 1080)

    def is_point_in_target_window(self, _sx: int, _sy: int, _hwnd: int) -> bool:
        return not self.occluded


def _profile() -> CalibrationProfile:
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
        updated_at="2026-12-19T00:00:00",
    )


def _snap(offline: bool = False, session_id: str = "sess1") -> GameStateSnapshot:
    return GameStateSnapshot(
        state=GameScreenState.FORGE_IDLE,
        reason="ok",
        session_id=session_id,
        frame_id="frm1",
        frame_width=800,
        frame_height=600,
        is_compatible=True,
        compatibility_status="COMPATIBLE",
        is_offline=offline,
    )


def _req(
    action_id: str = "a1",
    action_type: AutomationActionType = AutomationActionType.OPEN_AUTO,
    cx: int = 120,
    cy: int = 220,
    captured_at: float | None = None,
) -> AutomationActionRequest:
    return AutomationActionRequest(
        action_id=action_id,
        action_type=action_type,
        target_element_id="forge.auto_button",
        client_x=cx,
        client_y=cy,
        session_id="sess1",
        frame_id="frm1",
        frame_captured_monotonic=captured_at if captured_at is not None else time.monotonic(),
        profile_id="prof_1",
        profile_revision="2026-12-19T00:00:00",
        expected_state="FORGE_IDLE",
        preconditions=("ok",),
        expected_postcondition="menu",
        justification="test",
    )


def _el(status: RecognitionStatus = RecognitionStatus.DETECTED) -> ElementRecognitionResult:
    return ElementRecognitionResult(
        element_id="forge.auto_button",
        friendly_name="Auto",
        status=status,
        detected_box=BoundingBox(100, 200, 40, 40),
        score=0.95,
    )


def test_executor_blocks_invalid_preconditions_and_deduplicates(tmp_path: Path) -> None:
    _ = tmp_path
    estop = EmergencyStopController()
    guard = AutomationGuard(estop)
    sim = SimulatedInputBackend()
    real_mock = SimulatedInputBackend()
    real_mock.is_simulation = False
    executor = ActionExecutor(ClickValidator(guard), InputAdapter(sim, real_mock))

    prof = _profile()
    win = _win()
    wm = _StubWM(win)

    auth_real = AutomationAuthorization(
        mode=ExecutionMode.TEST_OPEN_AUTO,
        real_execution_authorized=True,
        terms_confirmed=True,
        authorized_profile_id="prof_1",
    )

    # 1. Valid real-path execution (using mock backend)
    res_ok = executor.execute(
        _req("act_ok"),
        ClickValidationContext(auth_real, False, win.identity, wm, prof, _snap(), _el()),  # type: ignore[arg-type]
    )
    assert res_ok.status == ActionExecutionStatus.SENT
    assert (res_ok.screen_x, res_ok.screen_y) == (220, 270)

    # 2. Duplicate action_id rejected
    res_dup = executor.execute(
        _req("act_ok"),
        ClickValidationContext(auth_real, False, win.identity, wm, prof, _snap(), _el()),  # type: ignore[arg-type]
    )
    assert res_dup.status == ActionExecutionStatus.REJECTED

    # 3. Unauthorized real execution rejected
    auth_no = AutomationAuthorization(
        mode=ExecutionMode.TEST_OPEN_AUTO, real_execution_authorized=False
    )
    assert (
        executor.execute(
            _req("act_no"),
            ClickValidationContext(auth_no, False, win.identity, wm, prof, _snap(), _el()),  # type: ignore[arg-type]
        ).status
        == ActionExecutionStatus.REJECTED
    )

    # 4. Out-of-bounds, minimized, non-foreground, occluded, stale frame, offline, ambiguous
    for aid, r, w_mod, occ, st, off, el_st in [
        ("oob", _req("oob", cx=999), win, False, 0.0, False, RecognitionStatus.DETECTED),
        ("min", _req("min"), _win(minimized=True), False, 0.0, False, RecognitionStatus.DETECTED),
        (
            "nofg",
            _req("nofg"),
            _win(foreground=False),
            False,
            0.0,
            False,
            RecognitionStatus.DETECTED,
        ),
        ("occ", _req("occ"), win, True, 0.0, False, RecognitionStatus.DETECTED),
        (
            "stale",
            _req("stale", captured_at=time.monotonic() - 10.0),
            win,
            False,
            0.0,
            False,
            RecognitionStatus.DETECTED,
        ),
        ("off", _req("off"), win, False, 0.0, True, RecognitionStatus.DETECTED),
        ("amb", _req("amb"), win, False, 0.0, False, RecognitionStatus.AMBIGUOUS),
    ]:
        _ = st
        ctx = ClickValidationContext(
            auth_real,
            False,
            w_mod.identity,
            _StubWM(w_mod, occluded=occ),  # type: ignore[arg-type]
            prof,
            _snap(offline=off),
            _el(el_st),
        )
        assert executor.execute(r, ctx).status == ActionExecutionStatus.REJECTED, aid

    # 5. TEST_OPEN_AUTO rejects START_FORGE
    assert (
        executor.execute(
            _req("disallowed", action_type=AutomationActionType.START_FORGE),
            ClickValidationContext(auth_real, False, win.identity, wm, prof, _snap(), _el()),  # type: ignore[arg-type]
        ).status
        == ActionExecutionStatus.REJECTED
    )

    # 6. Emergency stop blocks execution
    estop.trigger("F8")
    assert (
        executor.execute(
            _req("after_estop"),
            ClickValidationContext(auth_real, False, win.identity, wm, prof, _snap(), _el()),  # type: ignore[arg-type]
        ).status
        == ActionExecutionStatus.REJECTED
    )


def test_virtual_coords_and_default_disabled_windows_backend() -> None:
    wb = WindowsInputBackend()
    assert wb.enabled is False
    nx, ny = compute_absolute_virtual_coords(-960, 540, -1920, 0, 3840, 1080)
    assert 0 <= nx <= 65535 and 0 <= ny <= 65535
