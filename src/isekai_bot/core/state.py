"""Explicit application state machine."""

from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum

from isekai_bot.core.exceptions import InvalidStateTransitionError


class AppState(StrEnum):
    """Operational states for the diagnostics application."""

    DISCONNECTED = "DISCONNECTED"
    DETECTING = "DETECTING"
    CONNECTED = "CONNECTED"
    CAPTURING = "CAPTURING"
    WINDOW_UNAVAILABLE = "WINDOW_UNAVAILABLE"
    ERROR = "ERROR"


ALLOWED_TRANSITIONS: dict[AppState, frozenset[AppState]] = {
    AppState.DISCONNECTED: frozenset(
        {
            AppState.DISCONNECTED,
            AppState.DETECTING,
            AppState.CONNECTED,
            AppState.ERROR,
        }
    ),
    AppState.DETECTING: frozenset(
        {
            AppState.DISCONNECTED,
            AppState.CONNECTED,
            AppState.ERROR,
        }
    ),
    AppState.CONNECTED: frozenset(
        {
            AppState.DISCONNECTED,
            AppState.DETECTING,
            AppState.CONNECTED,
            AppState.CAPTURING,
            AppState.WINDOW_UNAVAILABLE,
            AppState.ERROR,
        }
    ),
    AppState.CAPTURING: frozenset(
        {
            AppState.CONNECTED,
            AppState.WINDOW_UNAVAILABLE,
            AppState.DISCONNECTED,
            AppState.ERROR,
        }
    ),
    AppState.WINDOW_UNAVAILABLE: frozenset(
        {
            AppState.DISCONNECTED,
            AppState.DETECTING,
            AppState.CONNECTED,
            AppState.ERROR,
        }
    ),
    AppState.ERROR: frozenset(
        {
            AppState.DISCONNECTED,
            AppState.DETECTING,
            AppState.CONNECTED,
            AppState.ERROR,
        }
    ),
}

STATE_LABELS_PT_BR: dict[AppState, str] = {
    AppState.DISCONNECTED: "Desconectado",
    AppState.DETECTING: "Detectando janelas",
    AppState.CONNECTED: "Conectado",
    AppState.CAPTURING: "Capturando tela",
    AppState.WINDOW_UNAVAILABLE: "Janela indisponível",
    AppState.ERROR: "Erro",
}


@dataclass(frozen=True, slots=True)
class StateSnapshot:
    """Immutable snapshot of current application state."""

    state: AppState
    message: str
    error: str | None = None


class StateManager:
    """Thread-safe state machine with validated transitions."""

    def __init__(
        self,
        initial_state: AppState = AppState.DISCONNECTED,
        initial_message: str = "Aguardando seleção de janela.",
    ) -> None:
        self._lock = threading.RLock()
        self._snapshot = StateSnapshot(state=initial_state, message=initial_message, error=None)
        self._listeners: list[Callable[[StateSnapshot], None]] = []

    @property
    def current(self) -> AppState:
        with self._lock:
            return self._snapshot.state

    @property
    def snapshot(self) -> StateSnapshot:
        with self._lock:
            return self._snapshot

    def subscribe(self, callback: Callable[[StateSnapshot], None]) -> None:
        """Register a listener notified after state changes."""
        with self._lock:
            self._listeners.append(callback)

    def can_transition(self, target: AppState) -> bool:
        """Return whether transitioning to target is allowed from current state."""
        with self._lock:
            return target in ALLOWED_TRANSITIONS[self._snapshot.state]

    def transition_to(
        self,
        target: AppState,
        message: str = "",
        error: str | None = None,
    ) -> StateSnapshot:
        """Validate and apply a state transition."""
        with self._lock:
            current = self._snapshot.state
            if target not in ALLOWED_TRANSITIONS[current]:
                raise InvalidStateTransitionError(
                    f"Transição de estado inválida: {current.value} -> {target.value}"
                )
            resolved_message = message or STATE_LABELS_PT_BR[target]
            new_snapshot = StateSnapshot(state=target, message=resolved_message, error=error)
            self._snapshot = new_snapshot
            listeners = list(self._listeners)

        for listener in listeners:
            listener(new_snapshot)
        return new_snapshot
