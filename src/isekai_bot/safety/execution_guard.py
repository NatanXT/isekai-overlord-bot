"""Operational safety guards (fail-closed diagnostics mode)."""

from __future__ import annotations

from enum import StrEnum

from isekai_bot.core.exceptions import SafetyGuardError
from isekai_bot.core.state import AppState
from isekai_bot.platform.windows.window_models import WindowIdentity, WindowInfo


class OperationMode(StrEnum):
    """Supported execution modes."""

    DIAGNOSTICS = "DIAGNOSTICS"


class ExecutionGuard:
    """Enforces fail-closed invariants before any window or capture action."""

    def __init__(self, mode: OperationMode = OperationMode.DIAGNOSTICS) -> None:
        self.mode = mode

    @staticmethod
    def assert_capture_allowed(
        app_state: AppState,
        window: WindowInfo | None,
        expected_identity: WindowIdentity | None,
    ) -> None:
        """Verify that capture is safe and permitted in the current state."""
        if app_state != AppState.CONNECTED:
            raise SafetyGuardError(
                f"Captura bloqueada no estado atual ({app_state.value}). Conecte-se a uma janela válida."
            )
        if window is None or expected_identity is None:
            raise SafetyGuardError("Captura bloqueada: nenhuma janela selecionada.")
        if (
            window.identity.hwnd != expected_identity.hwnd
            or window.identity.pid != expected_identity.pid
        ):
            raise SafetyGuardError("Captura bloqueada: identidade da janela divergente.")
        if not window.state.is_valid or not window.state.is_visible:
            raise SafetyGuardError("Captura bloqueada: janela indisponível ou invisível.")
        if window.state.is_minimized:
            raise SafetyGuardError("Captura bloqueada: janela minimizada.")
        if not window.geometry.is_valid_client_area():
            raise SafetyGuardError("Captura bloqueada: área cliente com dimensões inválidas.")

    def assert_automation_disabled(self) -> None:
        """Explicitly block automated input actions in R0.1.0-A diagnostics mode."""
        raise SafetyGuardError(
            "Automação de entrada (cliques/teclado) está desativada na entrega R0.1.0-A (modo Diagnóstico)."
        )
