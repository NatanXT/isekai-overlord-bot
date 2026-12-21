"""Pre-click validation of session, geometry, DPI, foreground, occlusion, and frame freshness."""

from __future__ import annotations

import time
from dataclasses import dataclass

from isekai_bot.automation.models import (
    AutomationActionRequest,
    AutomationActionType,
    ExecutionMode,
)
from isekai_bot.core.exceptions import (
    SafetyGuardError,
    WindowIdentityMismatchError,
    WindowUnavailableError,
)
from isekai_bot.platform.windows.window_manager import WindowManager
from isekai_bot.platform.windows.window_models import WindowIdentity
from isekai_bot.safety.automation_guard import AutomationAuthorization, AutomationGuard
from isekai_bot.vision.calibration.models import CalibrationProfile, CompatibilityStatus
from isekai_bot.vision.calibration.validation import validate_profile_compatibility
from isekai_bot.vision.recognition.models import (
    ArrowClassification,
    ElementRecognitionResult,
    GameScreenState,
    GameStateSnapshot,
    RecognitionStatus,
)

_ACTION_ALLOWED_STATES: dict[AutomationActionType, frozenset[GameScreenState]] = {
    AutomationActionType.OPEN_AUTO: frozenset({GameScreenState.FORGE_IDLE}),
    AutomationActionType.OPEN_RARITY_SELECTOR: frozenset({GameScreenState.AUTO_FORGE_MENU}),
    AutomationActionType.SELECT_RARITY: frozenset({GameScreenState.AUTO_FORGE_MENU}),
    AutomationActionType.OPEN_HAMMER_SELECTOR: frozenset({GameScreenState.AUTO_FORGE_MENU}),
    AutomationActionType.SELECT_HAMMER_OPTION: frozenset({GameScreenState.AUTO_FORGE_MENU}),
    AutomationActionType.SELECT_MAX_HAMMERS: frozenset({GameScreenState.AUTO_FORGE_MENU}),
    AutomationActionType.START_FORGE: frozenset({GameScreenState.AUTO_FORGE_MENU}),
    AutomationActionType.OPEN_EQUIPMENT: frozenset({GameScreenState.EQUIPMENT_FOUND}),
    AutomationActionType.EQUIP_ITEM: frozenset({GameScreenState.EQUIPMENT_COMPARISON}),
    AutomationActionType.SELL_ITEM: frozenset({GameScreenState.EQUIPMENT_COMPARISON}),
}

_ACTION_EXPECTED_ELEMENTS: dict[AutomationActionType, str] = {
    AutomationActionType.OPEN_AUTO: "forge.auto_button",
    AutomationActionType.OPEN_RARITY_SELECTOR: "forge.rarity_selector",
    AutomationActionType.OPEN_HAMMER_SELECTOR: "forge.hammer_selector",
    AutomationActionType.SELECT_MAX_HAMMERS: "forge.hammer_max_button",
    AutomationActionType.START_FORGE: "forge.start_button",
    AutomationActionType.OPEN_EQUIPMENT: "equipment.result_item",
    AutomationActionType.EQUIP_ITEM: "equipment.equip_button",
    AutomationActionType.SELL_ITEM: "equipment.sell_button",
}


@dataclass(frozen=True, slots=True)
class ClickValidationContext:
    """All live and visual evidence required to validate an action before clicking."""

    auth: AutomationAuthorization
    is_paused: bool
    expected_identity: WindowIdentity | None
    window_manager: WindowManager
    profile: CalibrationProfile
    snapshot: GameStateSnapshot
    element_result: ElementRecognitionResult | None
    max_frame_age_s: float = 3.0
    is_real_backend: bool = False


class ClickValidator:
    """Enforces strict fail-closed preconditions before any simulated or real click."""

    def __init__(self, guard: AutomationGuard) -> None:
        self._guard = guard

    def validate_and_resolve(
        self,
        request: AutomationActionRequest,
        ctx: ClickValidationContext,
    ) -> tuple[int, int]:
        """Validate preconditions and return physical screen (x, y) coordinates."""
        self._guard.assert_action_authorized(
            action_type=request.action_type,
            auth=ctx.auth,
            is_paused=ctx.is_paused,
            is_real_backend=ctx.is_real_backend,
        )

        is_real = ctx.auth.mode != ExecutionMode.SIMULATION

        if ctx.snapshot.is_offline and is_real:
            raise SafetyGuardError("Análise offline jamais pode autorizar cliques reais.")

        # 1. Session & frame provenance checks
        if ctx.expected_identity is None:
            raise SafetyGuardError("Nenhuma janela conectada para validar coordenadas.")

        if (
            ctx.snapshot.session_id != request.session_id
            or ctx.snapshot.frame_id != request.frame_id
            or (ctx.expected_identity.session_id or "") != request.session_id
        ):
            raise SafetyGuardError(
                "Sessão ou frame divergente entre janela conectada, captura e requisição."
            )

        if ctx.auth.authorized_session_id and request.session_id != ctx.auth.authorized_session_id:
            raise SafetyGuardError("Sessão atual difere da sessão explicitamente autorizada.")

        if not ctx.snapshot.is_compatible:
            raise SafetyGuardError(
                f"Estado visual incompatível ({ctx.snapshot.compatibility_status})."
            )

        # 2. Action <-> visual state <-> element compatibility checks
        if ctx.snapshot.state.value != request.expected_state:
            raise SafetyGuardError(
                f"Estado visual atual ({ctx.snapshot.state.value}) difere do esperado ({request.expected_state})."
            )

        allowed_states = _ACTION_ALLOWED_STATES.get(request.action_type)
        if allowed_states is not None and ctx.snapshot.state not in allowed_states:
            raise SafetyGuardError(
                f"Ação '{request.action_type.value}' incompatível com estado '{ctx.snapshot.state.value}'."
            )

        expected_el = _ACTION_EXPECTED_ELEMENTS.get(request.action_type)
        if expected_el is not None and request.target_element_id != expected_el:
            raise SafetyGuardError(
                f"Elemento solicitado '{request.target_element_id}' incompatível com '{request.action_type.value}'."
            )
        if request.action_type == AutomationActionType.SELECT_HAMMER_OPTION and not (
            request.target_element_id == "forge.hammer_options_region"
            or request.target_element_id.startswith("forge.hammer_option_")
        ):
            raise SafetyGuardError(
                f"SELECT_HAMMER_OPTION exige elemento da lista de martelos (recebido: '{request.target_element_id}')."
            )
        if request.action_type == AutomationActionType.EQUIP_ITEM:
            ind = ctx.snapshot.indicator_result
            if ind is None or ind.classification != ArrowClassification.UPGRADE:
                raise SafetyGuardError(
                    "EQUIP_ITEM bloqueado: indicador de comparação não é UPGRADE (seta verde)."
                )
        if request.action_type == AutomationActionType.SELL_ITEM:
            ind = ctx.snapshot.indicator_result
            if ind is None or ind.classification != ArrowClassification.DOWNGRADE:
                raise SafetyGuardError(
                    "SELL_ITEM bloqueado: indicador de comparação não é DOWNGRADE (seta vermelha)."
                )
        if request.action_type == AutomationActionType.SELECT_RARITY:
            if not request.target_element_id.startswith("rarity."):
                raise SafetyGuardError(
                    f"SELECT_RARITY exige elemento 'rarity.*' (recebido: '{request.target_element_id}')."
                )
            if (
                ctx.auth.authorized_rarity_id
                and request.target_element_id != ctx.auth.authorized_rarity_id
            ):
                raise SafetyGuardError(
                    f"Raridade '{request.target_element_id}' difere da raridade autorizada '{ctx.auth.authorized_rarity_id}'."
                )

        # 3. Frame freshness & profile checks
        frame_age = time.monotonic() - request.frame_captured_monotonic
        if frame_age < 0 or frame_age > ctx.max_frame_age_s:
            raise SafetyGuardError(
                f"Frame obsoleto ({frame_age:.2f}s > {ctx.max_frame_age_s:.2f}s)."
            )

        if (
            ctx.profile.profile_id != request.profile_id
            or ctx.profile.updated_at != request.profile_revision
        ):
            raise SafetyGuardError("Perfil de calibração alterado após a detecção.")

        if (
            ctx.auth.authorized_profile_id
            and ctx.profile.profile_id != ctx.auth.authorized_profile_id
        ):
            raise SafetyGuardError("Perfil ativo difere do perfil autorizado.")

        # 4. Recognized element identity, frame/session provenance, and bounding-box containment
        el_res = ctx.element_result
        if (
            el_res is None
            or el_res.status != RecognitionStatus.DETECTED
            or el_res.detected_box is None
        ):
            raise SafetyGuardError(
                f"Elemento '{request.target_element_id}' não está em estado DETECTED."
            )
        if el_res.element_id != request.target_element_id:
            raise SafetyGuardError(
                f"Identidade do elemento reconhecido ('{el_res.element_id}') diverge da requisição ('{request.target_element_id}')."
            )
        if el_res.frame_id and el_res.frame_id != request.frame_id:
            raise SafetyGuardError("Evidência do elemento pertence a outro frame.")
        if el_res.session_id and el_res.session_id != request.session_id:
            raise SafetyGuardError("Evidência do elemento pertence a outra sessão.")

        # 5. Live window revalidation
        try:
            live_win = ctx.window_manager.refresh_window(ctx.expected_identity)
        except (WindowUnavailableError, WindowIdentityMismatchError) as exc:
            raise SafetyGuardError(f"Janela inválida no momento do clique: {exc}") from exc

        if (
            ctx.auth.authorized_hwnd is not None
            and live_win.identity.hwnd != ctx.auth.authorized_hwnd
        ):
            raise SafetyGuardError("HWND da janela atual difere da janela autorizada.")
        if ctx.auth.authorized_pid is not None and live_win.identity.pid != ctx.auth.authorized_pid:
            raise SafetyGuardError("PID da janela atual difere do processo autorizado.")

        if (
            ctx.auth.authorized_hwnd is not None
            and live_win.identity.hwnd != ctx.auth.authorized_hwnd
        ):
            raise SafetyGuardError("HWND da janela atual difere da janela autorizada.")
        if ctx.auth.authorized_pid is not None and live_win.identity.pid != ctx.auth.authorized_pid:
            raise SafetyGuardError("PID da janela atual difere do processo autorizado.")

        if not live_win.state.is_valid or not live_win.state.is_visible:
            raise SafetyGuardError("Janela indisponível ou invisível no momento do clique.")
        if live_win.state.is_minimized:
            raise SafetyGuardError("Janela minimizada; clique bloqueado.")

        if is_real and not live_win.state.is_foreground:
            raise SafetyGuardError("Janela do jogo não está em primeiro plano.")

        compat = validate_profile_compatibility(ctx.profile, live_win)
        if compat.status != CompatibilityStatus.COMPATIBLE:
            raise SafetyGuardError(
                f"Perfil incompatível com a janela atual ({compat.status.value})."
            )

        # 6. Geometry, origin, monitor, DPI, and bounding-box containment checks
        cw = live_win.geometry.client_width
        ch = live_win.geometry.client_height
        if cw != ctx.snapshot.frame_width or ch != ctx.snapshot.frame_height:
            raise SafetyGuardError(
                f"Geometria da janela alterada ({cw}x{ch} != {ctx.snapshot.frame_width}x{ctx.snapshot.frame_height})."
            )
        if (
            request.frame_client_left is not None
            and live_win.geometry.client_left != request.frame_client_left
        ) or (
            request.frame_client_top is not None
            and live_win.geometry.client_top != request.frame_client_top
        ):
            raise SafetyGuardError("Posição da área cliente alterada após a captura.")
        if (
            request.frame_monitor_name is not None
            and live_win.monitor is not None
            and live_win.monitor.name != request.frame_monitor_name
        ):
            raise SafetyGuardError("Monitor da janela alterado após a captura.")
        if (
            request.frame_dpi is not None
            and live_win.monitor is not None
            and live_win.monitor.dpi_x != request.frame_dpi
        ):
            raise SafetyGuardError("DPI do monitor alterado após a captura.")

        box = el_res.detected_box
        if box.x < 0 or box.y < 0 or (box.x + box.width) > cw or (box.y + box.height) > ch:
            raise SafetyGuardError(
                f"Bounding box ({box.x},{box.y},{box.width}x{box.height}) excede área cliente ({cw}x{ch})."
            )
        if not (
            box.x <= request.client_x < (box.x + box.width)
            and box.y <= request.client_y < (box.y + box.height)
        ):
            raise SafetyGuardError(
                f"Coordenada ({request.client_x}, {request.client_y}) fora do bounding box reconhecido."
            )
        if not (
            box.x <= request.client_x < (box.x + box.width)
            and box.y <= request.client_y < (box.y + box.height)
        ):
            raise SafetyGuardError(
                f"Coordenada ({request.client_x}, {request.client_y}) fora do bounding box reconhecido."
            )

        screen_x, screen_y = live_win.geometry.client_to_screen(request.client_x, request.client_y)
        v_left, v_top, v_w, v_h = ctx.window_manager.get_virtual_screen_bounds()
        if (
            v_w > 0
            and v_h > 0
            and not (v_left <= screen_x < v_left + v_w and v_top <= screen_y < v_top + v_h)
        ):
            raise SafetyGuardError(
                f"Coordenada física ({screen_x}, {screen_y}) fora da área virtual."
            )

        if is_real and not ctx.window_manager.is_point_in_target_window(
            screen_x, screen_y, live_win.identity.hwnd
        ):
            raise SafetyGuardError(
                "Ponto de clique encoberto por outra janela ou fora da janela autorizada."
            )

        return (screen_x, screen_y)
