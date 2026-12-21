"""Centralized action executor with deduplication, validation, and audit logging."""

from __future__ import annotations

import logging
import threading
from collections import deque
from dataclasses import replace

from isekai_bot.automation.click_validation import ClickValidationContext, ClickValidator
from isekai_bot.automation.input_adapter import InputAdapter
from isekai_bot.automation.models import (
    ActionExecutionStatus,
    AutomationActionRequest,
    AutomationActionResult,
    ExecutionMode,
)
from isekai_bot.core.exceptions import SafetyGuardError

logger = logging.getLogger(__name__)


class ActionExecutor:
    """Single choke point for all simulated and real mouse actions in R0.1.0-D."""

    def __init__(self, validator: ClickValidator, input_adapter: InputAdapter) -> None:
        self._validator = validator
        self._input = input_adapter
        self._exec_lock = threading.Lock()
        self._seen_action_ids: set[str] = set()
        self._seen_order: deque[str] = deque(maxlen=2048)

    @property
    def is_real_backend_enabled(self) -> bool:
        real = getattr(self._input, "_real", None)
        return bool(real is not None and getattr(real, "enabled", False))

    def execute(
        self,
        request: AutomationActionRequest,
        ctx: ClickValidationContext,
    ) -> AutomationActionResult:
        with self._exec_lock:
            if request.action_id in self._seen_action_ids:
                return AutomationActionResult(
                    action_id=request.action_id,
                    action_type=request.action_type,
                    status=ActionExecutionStatus.REJECTED,
                    is_simulated=(ctx.auth.mode == ExecutionMode.SIMULATION),
                    reason=f"Ação duplicada rejeitada ({request.action_id}).",
                )

            try:
                eff_ctx = replace(ctx, is_real_backend=self.is_real_backend_enabled)
                screen_x, screen_y = self._validator.validate_and_resolve(request, eff_ctx)
            except SafetyGuardError as exc:
                logger.warning(
                    "Ação %s (%s) bloqueada: %s",
                    request.action_id,
                    request.action_type.value,
                    exc,
                )
                return AutomationActionResult(
                    action_id=request.action_id,
                    action_type=request.action_type,
                    status=ActionExecutionStatus.REJECTED,
                    is_simulated=(ctx.auth.mode == ExecutionMode.SIMULATION),
                    reason=str(exc),
                )

            if len(self._seen_order) == self._seen_order.maxlen:
                oldest = self._seen_order[0]
                self._seen_action_ids.discard(oldest)
            self._seen_order.append(request.action_id)
            self._seen_action_ids.add(request.action_id)
            use_real = ctx.auth.mode != ExecutionMode.SIMULATION

            try:
                was_simulated = self._input.dispatch_click(
                    screen_x=screen_x,
                    screen_y=screen_y,
                    use_real=use_real,
                )
            except Exception as exc:
                logger.exception("Falha ao enviar clique (%s): %s", request.action_id, exc)
                return AutomationActionResult(
                    action_id=request.action_id,
                    action_type=request.action_type,
                    status=ActionExecutionStatus.FAILED,
                    screen_x=screen_x,
                    screen_y=screen_y,
                    is_simulated=not use_real,
                    reason=f"Erro ao despachar entrada: {exc}",
                )

            status = (
                ActionExecutionStatus.SIMULATED if was_simulated else ActionExecutionStatus.SENT
            )
            logger.info(
                "Ação %s [%s] | alvo=%s | cliente=(%s,%s) | tela=(%s,%s) | sessao=%s | frame=%s",
                request.action_type.value,
                status.value,
                request.target_element_id,
                request.client_x,
                request.client_y,
                screen_x,
                screen_y,
                request.session_id,
                request.frame_id,
            )
            return AutomationActionResult(
                action_id=request.action_id,
                action_type=request.action_type,
                status=status,
                screen_x=screen_x,
                screen_y=screen_y,
                is_simulated=was_simulated,
                reason="Clique simulado registrado." if was_simulated else "Clique real enviado.",
            )
