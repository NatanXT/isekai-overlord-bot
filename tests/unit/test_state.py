"""Unit tests for explicit application state machine."""

from __future__ import annotations

import pytest

from isekai_bot.core.exceptions import InvalidStateTransitionError
from isekai_bot.core.state import AppState, StateManager, StateSnapshot


def test_valid_state_lifecycle() -> None:
    seen: list[StateSnapshot] = []
    sm = StateManager()
    sm.subscribe(seen.append)

    assert sm.current == AppState.DISCONNECTED
    sm.transition_to(AppState.DETECTING)
    sm.transition_to(AppState.DISCONNECTED)
    sm.transition_to(AppState.CONNECTED)
    sm.transition_to(AppState.CAPTURING)
    sm.transition_to(AppState.CONNECTED)
    sm.transition_to(AppState.WINDOW_UNAVAILABLE)
    sm.transition_to(AppState.DISCONNECTED)

    assert [s.state for s in seen] == [
        AppState.DETECTING,
        AppState.DISCONNECTED,
        AppState.CONNECTED,
        AppState.CAPTURING,
        AppState.CONNECTED,
        AppState.WINDOW_UNAVAILABLE,
        AppState.DISCONNECTED,
    ]


def test_invalid_transitions_raise() -> None:
    sm = StateManager()
    with pytest.raises(InvalidStateTransitionError):
        sm.transition_to(AppState.CAPTURING)

    sm.transition_to(AppState.DETECTING)
    with pytest.raises(InvalidStateTransitionError):
        sm.transition_to(AppState.CAPTURING)
