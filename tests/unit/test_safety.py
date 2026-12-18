"""Unit tests for operational fail-closed safety guards."""

from __future__ import annotations

from datetime import datetime

import pytest

from isekai_bot.core.exceptions import SafetyGuardError
from isekai_bot.core.state import AppState
from isekai_bot.platform.windows.window_models import (
    WindowGeometry,
    WindowIdentity,
    WindowInfo,
    WindowState,
)
from isekai_bot.safety.execution_guard import ExecutionGuard, OperationMode


def _valid_window() -> WindowInfo:
    return WindowInfo(
        identity=WindowIdentity(hwnd=1, pid=2),
        title="Isekai: Waifu Overlord",
        geometry=WindowGeometry(0, 0, 1280, 720, 0, 0, 1280, 720),
        state=WindowState(is_visible=True, is_minimized=False, is_foreground=True),
        monitor=None,
        updated_at=datetime.now(),
    )


@pytest.mark.parametrize(
    "state",
    [
        AppState.DISCONNECTED,
        AppState.DETECTING,
        AppState.CAPTURING,
        AppState.WINDOW_UNAVAILABLE,
        AppState.ERROR,
    ],
)
def test_capture_blocked_outside_connected_state(state: AppState) -> None:
    win = _valid_window()
    with pytest.raises(SafetyGuardError):
        ExecutionGuard.assert_capture_allowed(state, win, win.identity)


def test_capture_blocked_when_window_missing_or_mismatched() -> None:
    win = _valid_window()
    with pytest.raises(SafetyGuardError):
        ExecutionGuard.assert_capture_allowed(AppState.CONNECTED, None, win.identity)

    other_identity = WindowIdentity(hwnd=99, pid=99)
    with pytest.raises(SafetyGuardError):
        ExecutionGuard.assert_capture_allowed(AppState.CONNECTED, win, other_identity)


def test_capture_allowed_when_connected_and_valid() -> None:
    win = _valid_window()
    ExecutionGuard.assert_capture_allowed(AppState.CONNECTED, win, win.identity)


def test_automation_is_explicitly_disabled_in_diagnostics_mode() -> None:
    guard = ExecutionGuard()
    assert guard.mode == OperationMode.DIAGNOSTICS
    with pytest.raises(SafetyGuardError):
        guard.assert_automation_disabled()
