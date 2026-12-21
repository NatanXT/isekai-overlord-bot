"""Operational authorization guard for forge and equipment automation."""

from __future__ import annotations

from dataclasses import dataclass

from isekai_bot.automation.models import (
    AutomationActionType,
    EquipmentPolicy,
    ExecutionMode,
)
from isekai_bot.core.exceptions import SafetyGuardError
from isekai_bot.safety.emergency_stop import EmergencyStopController

ALLOWED_FORGE_ACTIONS: frozenset[AutomationActionType] = frozenset(
    {
        AutomationActionType.OPEN_AUTO,
        AutomationActionType.OPEN_RARITY_SELECTOR,
        AutomationActionType.SELECT_RARITY,
        AutomationActionType.OPEN_HAMMER_SELECTOR,
        AutomationActionType.SELECT_HAMMER_OPTION,
        AutomationActionType.SELECT_MAX_HAMMERS,
        AutomationActionType.START_FORGE,
        AutomationActionType.WAIT,
        AutomationActionType.PAUSE,
    }
)

ALLOWED_EQUIPMENT_ACTIONS: frozenset[AutomationActionType] = frozenset(
    {
        AutomationActionType.OPEN_EQUIPMENT,
        AutomationActionType.EQUIP_ITEM,
        AutomationActionType.SELL_ITEM,
    }
)


@dataclass(frozen=True, slots=True)
class AutomationAuthorization:
    """Explicit user authorization record for an operational run."""

    mode: ExecutionMode = ExecutionMode.SIMULATION
    real_execution_authorized: bool = False
    hammer_consumption_authorized: bool = False
    terms_confirmed: bool = False
    max_hammer_limit: int | None = None
    authorized_profile_id: str = ""
    authorized_rarity_id: str | None = None
    authorized_session_id: str = ""
    authorized_hwnd: int | None = None
    authorized_pid: int | None = None
    require_hotkey: bool = False
    equipment_policy: EquipmentPolicy = EquipmentPolicy.OBSERVE_ONLY
    equip_authorized: bool = False
    sell_authorized: bool = False
    max_cycles: int = 1
    max_duration_s: float = 600.0
    max_equipments: int = 50
    max_total_hammers: int | None = None


class AutomationGuard:
    """Fail-closed authorization checks for real and simulated actions."""

    def __init__(self, emergency_stop: EmergencyStopController) -> None:
        self._emergency_stop = emergency_stop

    def assert_action_authorized(
        self,
        action_type: AutomationActionType,
        auth: AutomationAuthorization,
        is_paused: bool,
        is_real_backend: bool = False,
    ) -> None:
        if self._emergency_stop.is_triggered:
            raise SafetyGuardError(
                f"Execução bloqueada por parada de emergência: {self._emergency_stop.reason}"
            )
        if is_paused:
            raise SafetyGuardError("Execução pausada; retomada requer nova validação visual.")
        if (
            action_type not in ALLOWED_FORGE_ACTIONS
            and action_type not in ALLOWED_EQUIPMENT_ACTIONS
        ):
            raise SafetyGuardError(f"Ação '{action_type.value}' desconhecida ou não permitida.")

        if auth.mode == ExecutionMode.SIMULATION:
            return

        if auth.max_hammer_limit is not None and auth.max_hammer_limit <= 0:
            raise SafetyGuardError(
                f"Limite por forja inválido ({auth.max_hammer_limit}); informe um inteiro positivo."
            )
        if auth.max_total_hammers is not None and auth.max_total_hammers <= 0:
            raise SafetyGuardError(
                f"Orçamento total de martelos inválido ({auth.max_total_hammers}); informe um inteiro positivo."
            )

        if (auth.require_hotkey or is_real_backend) and not self._emergency_stop.hotkey_registered:
            raise SafetyGuardError(
                "Execução real bloqueada: tecla global de emergência F8 não está registrada."
            )

        if not auth.real_execution_authorized or not auth.terms_confirmed:
            raise SafetyGuardError(
                "Execução real bloqueada: autorização explícita e confirmação de termos ausentes."
            )

        if (
            auth.mode == ExecutionMode.TEST_OPEN_AUTO
            and action_type != AutomationActionType.OPEN_AUTO
        ):
            raise SafetyGuardError(
                f"Modo 'Testar abertura do Auto' permite apenas OPEN_AUTO (recebido: {action_type.value})."
            )

        if auth.mode == ExecutionMode.SINGLE_FORGE_RUN and action_type in ALLOWED_EQUIPMENT_ACTIONS:
            raise SafetyGuardError(
                f"Execução única da forja não autoriza ação de equipamento '{action_type.value}'."
            )

        if (
            action_type == AutomationActionType.START_FORGE
            and not auth.hammer_consumption_authorized
        ):
            raise SafetyGuardError("Início da forja bloqueado: consumo de martelos não autorizado.")

        if action_type == AutomationActionType.EQUIP_ITEM and (
            not auth.equip_authorized
            or auth.equipment_policy
            not in (EquipmentPolicy.AUTO_EQUIP, EquipmentPolicy.FULL_MANAGEMENT)
        ):
            raise SafetyGuardError(
                "Equipagem automática bloqueada: permissão explícita para equipar não habilitada."
            )

        if action_type == AutomationActionType.SELL_ITEM and (
            not auth.sell_authorized
            or auth.equipment_policy
            not in (EquipmentPolicy.AUTO_SELL, EquipmentPolicy.FULL_MANAGEMENT)
        ):
            raise SafetyGuardError(
                "Venda automática bloqueada: permissão explícita para vender não habilitada."
            )
