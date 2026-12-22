"""Forge readiness assessment and controlled single-run workflow state machine."""

from __future__ import annotations

import logging
import threading
import time
import uuid
from collections.abc import Callable

import numpy as np

from isekai_bot.automation.action_executor import ActionExecutor
from isekai_bot.automation.click_validation import ClickValidationContext
from isekai_bot.automation.models import (
    ActionExecutionStatus,
    AutomationActionRequest,
    AutomationActionType,
    EquipmentPolicy,
    ExecutionMode,
    ForgeReadinessItem,
    ForgeReadinessReport,
    ForgeWorkflowProgress,
    HammerStrategy,
    StepStatus,
    WorkflowState,
)
from isekai_bot.core.exceptions import WindowIdentityMismatchError, WindowUnavailableError
from isekai_bot.platform.windows.window_manager import WindowManager
from isekai_bot.platform.windows.window_models import WindowInfo
from isekai_bot.safety.automation_guard import AutomationAuthorization
from isekai_bot.safety.emergency_stop import EmergencyStopController
from isekai_bot.vision.calibration.models import CalibrationProfile, SamplePolarity
from isekai_bot.vision.recognition.game_state_detector import GameStateDetector
from isekai_bot.vision.recognition.models import (
    ArrowClassification,
    ElementRecognitionResult,
    GameScreenState,
    GameStateSnapshot,
    RaritySelectorState,
    RecognitionStatus,
)
from isekai_bot.vision.recognition.recognition_service import RecognitionService

logger = logging.getLogger(__name__)

WORKFLOW_STEP_KEYS: tuple[str, ...] = (
    "identify_auto",
    "open_auto",
    "select_rarity",
    "confirm_rarity",
    "select_hammers",
    "confirm_hammers",
    "start_forge",
    "confirm_started",
)


def assess_forge_readiness(
    profile: CalibrationProfile | None,
    recognition_service: RecognitionService,
    desired_rarity_id: str | None = None,
    equipment_policy: EquipmentPolicy = EquipmentPolicy.OBSERVE_ONLY,
) -> ForgeReadinessReport:
    """Assess readiness separately per operational mode (R0.1.0-D.2 / Z.1)."""
    if profile is None:
        return ForgeReadinessReport(
            profile_id="",
            profile_name="(Nenhum)",
            test_open_auto_ready=False,
            test_open_auto_reason="Nenhum perfil de calibração selecionado.",
            single_forge_ready=False,
            single_forge_reason="Nenhum perfil de calibração selecionado.",
            items=(),
            mode_readiness={
                "SIMULATION": (False, "Selecione um perfil de calibração."),
                "TEST_OPEN_AUTO": (False, "Nenhum perfil de calibração selecionado."),
                "SINGLE_FORGE_RUN": (False, "Nenhum perfil de calibração selecionado."),
                "CONTINUOUS_CYCLE": (False, "Nenhum perfil de calibração selecionado."),
            },
        )

    def _check_el(eid: str, label: str) -> ForgeReadinessItem:
        refs = [
            r
            for r in profile.references.values()
            if r.element_id == eid and r.profile_id == profile.profile_id
        ]
        if not refs:
            return ForgeReadinessItem(eid, label, False, "Não calibrado")
        valid_pos = [
            r
            for r in refs
            if r.enabled
            and not r.needs_review
            and r.polarity == SamplePolarity.POSITIVE
            and r.width > 0
            and r.height > 0
        ]
        if not valid_pos:
            return ForgeReadinessItem(eid, label, False, "Requer revisão / desabilitado")
        for r in valid_pos:
            try:
                recognition_service.cache.get_or_load(recognition_service._templates_dir, r)
                return ForgeReadinessItem(eid, label, True, "Pronto")
            except Exception:
                continue
        return ForgeReadinessItem(eid, label, False, "PNG ausente ou inválido")

    _rarity_pt = {
        "rarity.legendary": "Raridade Lendário",
        "rarity.mythic": "Raridade Mítico",
        "rarity.sacred": "Raridade Sagrado",
    }
    items = [
        _check_el("forge.auto_button", "Botão Auto"),
        _check_el("forge.auto_dialog", "Janela Auto"),
        _check_el("forge.rarity_selector", "Seletor de raridade"),
        _check_el("forge.rarity_options_region", "Lista de raridades"),
        _check_el("forge.hammer_selector", "Seletor de martelos"),
        _check_el("forge.hammer_options_region", "Lista de martelos"),
        _check_el("forge.start_button", "Botão Iniciar"),
    ]
    if desired_rarity_id:
        items.append(
            _check_el(
                desired_rarity_id,
                _rarity_pt.get(desired_rarity_id, f"Raridade ({desired_rarity_id})"),
            )
        )

    eq_item = _check_el("equipment.result_item", "Equipamento obtido")
    eq_dialog = _check_el("equipment.comparison_dialog", "Janela de comparação")
    eq_ind = _check_el("equipment.comparison_indicator_region", "Região da seta")
    eq_up = _check_el("equipment.indicator_up", "Seta verde (Equipar)")
    eq_down = _check_el("equipment.indicator_down", "Seta vermelha (Vender)")
    eq_equip = _check_el("equipment.equip_button", "Botão Equipar")
    eq_sell = _check_el("equipment.sell_button", "Botão Vender")
    if equipment_policy != EquipmentPolicy.OBSERVE_ONLY:
        items.extend([eq_item, eq_dialog, eq_ind])
        if equipment_policy in (EquipmentPolicy.AUTO_EQUIP, EquipmentPolicy.FULL_MANAGEMENT):
            items.extend([eq_up, eq_equip])
        if equipment_policy in (EquipmentPolicy.AUTO_SELL, EquipmentPolicy.FULL_MANAGEMENT):
            items.extend([eq_down, eq_sell])

    by_id = {it.element_id: it for it in items}
    auto_missing = [
        it.label_pt
        for it in (by_id["forge.auto_button"], by_id["forge.auto_dialog"])
        if not it.ready
    ]
    auto_ok = len(auto_missing) == 0
    auto_reason = (
        "Pronto para testar abertura do Auto."
        if auto_ok
        else f"Falta calibrar: {', '.join(auto_missing)}."
    )

    forge_req_ids = {
        "forge.auto_button",
        "forge.auto_dialog",
        "forge.rarity_selector",
        "forge.rarity_options_region",
        "forge.hammer_selector",
        "forge.hammer_options_region",
        "forge.start_button",
    }
    if desired_rarity_id:
        forge_req_ids.add(desired_rarity_id)

    missing_full: list[str] = []
    for it in items:
        if it.element_id not in forge_req_ids:
            continue
        if not it.ready:
            missing_full.append(it.label_pt)

    full_ok = len(missing_full) == 0
    full_reason = (
        "Pronto para execução única da forja."
        if full_ok
        else f"Pendências: {', '.join(missing_full)}."
    )

    def _eval_eq(extra: list[ForgeReadinessItem]) -> tuple[bool, str]:
        miss = list(missing_full)
        for it in extra:
            if not it.ready:
                miss.append(it.label_pt)
        if not miss:
            return (True, "Pronto para o modo selecionado.")
        return (False, f"Pendências: {', '.join(miss)}.")

    obs_res = _eval_eq([eq_item])
    rec_res = _eval_eq([eq_item, eq_dialog, eq_ind])
    eq_res = _eval_eq([eq_item, eq_dialog, eq_ind, eq_up, eq_equip])
    sell_res = _eval_eq([eq_item, eq_dialog, eq_ind, eq_down, eq_sell])
    full_mgmt_res = _eval_eq([eq_item, eq_dialog, eq_ind, eq_up, eq_down, eq_equip, eq_sell])

    policy_map = {
        EquipmentPolicy.OBSERVE_ONLY: obs_res,
        EquipmentPolicy.RECOMMEND_ONLY: rec_res,
        EquipmentPolicy.AUTO_EQUIP: eq_res,
        EquipmentPolicy.AUTO_SELL: sell_res,
        EquipmentPolicy.FULL_MANAGEMENT: full_mgmt_res,
    }
    mode_readiness = {
        "SIMULATION": (True, "Simulação disponível (sem cliques reais)."),
        "TEST_OPEN_AUTO": (auto_ok, auto_reason),
        "SINGLE_FORGE_RUN": (full_ok, full_reason),
        "OBSERVE_ONLY": obs_res,
        "RECOMMEND_ONLY": rec_res,
        "AUTO_EQUIP": eq_res,
        "AUTO_SELL": sell_res,
        "FULL_MANAGEMENT": full_mgmt_res,
        "CONTINUOUS_CYCLE": policy_map[equipment_policy],
    }

    return ForgeReadinessReport(
        profile_id=profile.profile_id,
        profile_name=profile.name,
        test_open_auto_ready=auto_ok,
        test_open_auto_reason=auto_reason,
        single_forge_ready=full_ok,
        single_forge_reason=full_reason,
        items=tuple(items),
        mode_readiness=mode_readiness,
    )


class ForgeWorkflowEngine:
    """Executes one controlled forge workflow with focus-wait and pre/post verification."""

    def __init__(
        self,
        detector: GameStateDetector,
        executor: ActionExecutor,
        window_manager: WindowManager,
        emergency_stop: EmergencyStopController,
        capture_with_reason_fn: Callable[[], tuple[object | None, str | None, str]],
        get_window_fn: Callable[[], WindowInfo | None],
        stabilization_delay_s: float = 0.6,
        max_attempts_per_step: int = 2,
        step_timeout_s: float = 15.0,
        focus_wait_timeout_s: float = 30.0,
        on_progress: Callable[[ForgeWorkflowProgress], None] | None = None,
    ) -> None:
        self._detector = detector
        self._executor = executor
        self._window_manager = window_manager
        self._emergency_stop = emergency_stop
        self._capture_with_reason = capture_with_reason_fn
        self._get_window = get_window_fn
        self._stabilization_delay_s = max(0.05, stabilization_delay_s)
        self._max_attempts = max(1, max_attempts_per_step)
        self._step_timeout_s = max(2.0, step_timeout_s)
        self._focus_wait_timeout_s = max(0.5, focus_wait_timeout_s)
        self._on_progress = on_progress

        self._lock = threading.RLock()
        self._paused = False
        self._stopped = False
        self._manual_hammer_confirmed = False
        self._resume_event = threading.Event()
        self._resume_event.set()
        self._confirm_event = threading.Event()

    def pause(self, reason: str = "Pausado pelo usuário.") -> None:
        with self._lock:
            self._paused = True
            self._resume_event.clear()
        logger.info("Workflow pausado: %s", reason)

    def resume(self) -> None:
        with self._lock:
            self._paused = False
            self._resume_event.set()
        logger.info("Retomada solicitada (nova captura obrigatória).")

    def stop(self) -> None:
        with self._lock:
            self._stopped = True
            self._paused = False
            self._resume_event.set()
            self._confirm_event.set()

    def confirm_manual_hammers(self) -> None:
        with self._lock:
            self._manual_hammer_confirmed = True
            self._confirm_event.set()

    def _wait_if_paused(self, state_cb: Callable[[WorkflowState, str], None]) -> tuple[bool, bool]:
        """Wait while paused; returns (continue_ok, was_paused)."""
        was_paused = False
        while self._paused and not self._stopped and not self._emergency_stop.is_triggered:
            was_paused = True
            state_cb(WorkflowState.PAUSED, "Execução pausada; clique em Retomar para revalidar.")
            self._resume_event.wait(timeout=0.1)
        return (not self._stopped and not self._emergency_stop.is_triggered, was_paused)

    def _wait_for_game_focus(
        self,
        auth: AutomationAuthorization,
        state_cb: Callable[[WorkflowState, str], None],
    ) -> tuple[bool, WorkflowState, str]:
        """Wait passively until the authorized game window has foreground focus (no SetForegroundWindow)."""
        if auth.mode == ExecutionMode.SIMULATION:
            return (True, WorkflowState.READY, "")

        win = self._get_window()
        if win is None:
            return (False, WorkflowState.ERROR, "Nenhuma janela conectada para aguardar foco.")

        deadline = time.monotonic() + self._focus_wait_timeout_s
        waited = False
        last_emit_ts = 0.0
        last_msg = ""
        while time.monotonic() < deadline:
            if self._stopped or self._emergency_stop.is_triggered:
                return (
                    False,
                    WorkflowState.STOPPED,
                    "Execução interrompida durante espera pelo foco.",
                )

            if self._paused:
                ok_pause, _ = self._wait_if_paused(state_cb)
                if not ok_pause:
                    return (False, WorkflowState.STOPPED, "Execução interrompida.")

            try:
                live = self._window_manager.refresh_window(win.identity)
            except (WindowUnavailableError, WindowIdentityMismatchError) as exc:
                return (False, WorkflowState.ERROR, f"Janela perdida ao aguardar foco: {exc}")

            if (
                live.state.is_valid
                and live.state.is_visible
                and not live.state.is_minimized
                and live.state.is_foreground
            ):
                if waited:
                    time.sleep(min(0.25, self._stabilization_delay_s))
                return (True, WorkflowState.READY, "")

            waited = True
            remaining = max(0.0, deadline - time.monotonic())
            msg = (
                f"Jogo minimizado; restaure e clique na janela do jogo ({remaining:.0f}s restantes)..."
                if live.state.is_minimized
                else f"Aguardando você retornar à janela do jogo ({remaining:.0f}s restantes; F8 cancela)..."
            )
            now = time.monotonic()
            if msg != last_msg and (now - last_emit_ts >= 1.0 or last_emit_ts == 0.0):
                state_cb(WorkflowState.WAITING_FOR_GAME_FOCUS, msg)
                last_emit_ts = now
                last_msg = msg
            time.sleep(0.15)

        return (
            False,
            WorkflowState.TIMEOUT,
            f"Tempo esgotado ({self._focus_wait_timeout_s:.1f}s) aguardando foco na janela do jogo.",
        )

    def _capture_and_detect(
        self,
        profile: CalibrationProfile,
        desired_rarity_id: str | None,
    ) -> tuple[GameStateSnapshot | None, float, WindowInfo | None, str]:
        raw_frame, err_reason, sess_id = self._capture_with_reason()
        captured_at = time.monotonic()
        if raw_frame is None:
            return (None, captured_at, None, err_reason or "Captura indisponível.")
        frame_bgr = np.asarray(raw_frame, dtype=np.uint8)
        win = self._get_window()
        snap = self._detector.detect_state(
            frame_bgr=frame_bgr,
            profile=profile,
            session_id=sess_id,
            frame_id=f"wf_{uuid.uuid4().hex[:10]}",
            window=win,
            selected_rarity_element_id=desired_rarity_id,
            is_offline=False,
        )
        return (snap, captured_at, win, "")

    def run(
        self,
        profile: CalibrationProfile,
        auth: AutomationAuthorization,
        desired_rarity_id: str | None = None,
        hammer_strategy: HammerStrategy = HammerStrategy.MAX_AVAILABLE,
        custom_hammer_quantity: int | None = None,
        auto_confirm_hammers_for_test: bool = False,
        reset_flags: bool = True,
        dry_prepare_only: bool = False,
    ) -> ForgeWorkflowProgress:
        run_id = f"run_{uuid.uuid4().hex[:8]}"
        t_start = time.monotonic()
        steps: dict[str, StepStatus] = {k: StepStatus.PENDING for k in WORKFLOW_STEP_KEYS}
        if reset_flags:
            self._stopped = False
            self._paused = False
            self._resume_event.set()
        allow_auto_confirm = (
            auto_confirm_hammers_for_test and not self._executor.is_real_backend_enabled
        )
        self._manual_hammer_confirmed = allow_auto_confirm
        self._confirm_event.clear()

        last_action = "-"
        next_action = "-"
        recognized_rarity = "-"
        selected_hammers = "Não confirmado"
        expected_hammer_qty: int | None = None
        forges_started = 0
        forges_confirmed = 0
        hammers_reserved = 0
        hammers_consumed = 0
        effective_hammer_limit: int | None = (
            min(auth.max_hammer_limit, auth.max_total_hammers)
            if (auth.max_hammer_limit is not None and auth.max_total_hammers is not None)
            else (
                auth.max_hammer_limit
                if auth.max_hammer_limit is not None
                else auth.max_total_hammers
            )
        )
        state = WorkflowState.PREFLIGHT_CHECK
        reason = "Iniciando verificação prévia."

        def _emit(
            new_state: WorkflowState | None = None,
            new_reason: str | None = None,
            manual_needed: bool = False,
            manual_prompt: str = "",
        ) -> ForgeWorkflowProgress:
            nonlocal state, reason
            if new_state is not None:
                state = new_state
            if new_reason is not None:
                reason = new_reason
            prog = ForgeWorkflowProgress(
                run_id=run_id,
                mode=auth.mode,
                state=state,
                steps=dict(steps),
                last_action=last_action,
                next_action=next_action,
                recognized_rarity=recognized_rarity,
                selected_hammers=selected_hammers,
                elapsed_s=round(time.monotonic() - t_start, 2),
                reason=reason,
                manual_confirmation_needed=manual_needed,
                manual_confirmation_prompt=manual_prompt,
                forges_started=forges_started,
                forges_confirmed=forges_confirmed,
                hammers_reserved=hammers_reserved,
                hammers_consumed=hammers_consumed,
            )
            if state in (WorkflowState.PAUSED, WorkflowState.ERROR, WorkflowState.TIMEOUT):
                logger.warning(
                    "Evidência operacional [%s] | run=%s | última_ação=%s | próxima=%s | raridade=%s | martelos=%s | motivo=%s",
                    state.value,
                    run_id,
                    last_action,
                    next_action,
                    recognized_rarity,
                    selected_hammers,
                    reason,
                )
            if self._on_progress is not None:
                self._on_progress(prog)
            return prog

        def _dispatch_click(
            action_type: AutomationActionType,
            element_id: str,
            snap: GameStateSnapshot,
            captured_at: float,
            win: WindowInfo | None,
            justification: str,
            postcondition: str,
        ) -> tuple[bool, str]:
            nonlocal last_action
            el_res = snap.element_results.get(element_id)
            if el_res is None or el_res.detected_box is None:
                return (False, f"Elemento '{element_id}' sem coordenadas válidas.")
            cx, cy = el_res.detected_box.center
            req = AutomationActionRequest(
                action_id=f"act_{uuid.uuid4().hex[:10]}",
                action_type=action_type,
                target_element_id=element_id,
                client_x=cx,
                client_y=cy,
                session_id=snap.session_id,
                frame_id=snap.frame_id,
                frame_captured_monotonic=captured_at,
                profile_id=profile.profile_id,
                profile_revision=profile.updated_at,
                expected_state=snap.state.value,
                preconditions=(f"state={snap.state.value}", f"el={element_id}"),
                expected_postcondition=postcondition,
                justification=justification,
                frame_client_left=win.geometry.client_left if win else None,
                frame_client_top=win.geometry.client_top if win else None,
                frame_monitor_name=win.monitor.name if (win and win.monitor) else None,
                frame_dpi=win.monitor.dpi_x if (win and win.monitor) else None,
            )
            ctx = ClickValidationContext(
                auth=auth,
                is_paused=self._paused,
                expected_identity=win.identity if win is not None else None,
                window_manager=self._window_manager,
                profile=profile,
                snapshot=snap,
                element_result=el_res,
            )
            res = self._executor.execute(req, ctx)
            last_action = f"{action_type.value} ({res.status.value})"
            ok = res.status in (ActionExecutionStatus.SIMULATED, ActionExecutionStatus.SENT)
            return (ok, res.reason)

        if self._emergency_stop.is_triggered:
            return _emit(
                WorkflowState.STOPPED, f"Parada de emergência ativa: {self._emergency_stop.reason}"
            )
        if auth.max_hammer_limit is not None and auth.max_hammer_limit <= 0:
            return _emit(
                WorkflowState.PAUSED,
                f"Limite por forja inválido ({auth.max_hammer_limit}); informe um inteiro positivo.",
            )
        if auth.max_total_hammers is not None and auth.max_total_hammers <= 0:
            return _emit(
                WorkflowState.PAUSED,
                f"Orçamento total inválido ({auth.max_total_hammers}); informe um inteiro positivo.",
            )
        if (
            auth.mode != ExecutionMode.SIMULATION
            and auth.require_hotkey
            and not self._emergency_stop.hotkey_registered
        ):
            return _emit(
                WorkflowState.ERROR,
                "Execução real bloqueada: tecla global de emergência F8 não está registrada.",
            )

        _emit(WorkflowState.PREFLIGHT_CHECK, "Verificando foco do jogo...")
        ok_focus, focus_state, focus_msg = self._wait_for_game_focus(auth, lambda s, r: _emit(s, r))
        if not ok_focus:
            return _emit(focus_state, focus_msg)

        # Fresh capture AFTER focus is confirmed
        snap, cap_ts, win, err = self._capture_and_detect(profile, desired_rarity_id)
        if snap is None:
            return _emit(WorkflowState.ERROR, err)
        if not snap.is_compatible:
            return _emit(WorkflowState.ERROR, f"Incompatível: {snap.reason}")

        # Step 1: Identify and open Auto if needed
        if snap.state == GameScreenState.FORGE_IDLE:
            steps["identify_auto"] = StepStatus.CONFIRMED
            steps["open_auto"] = StepStatus.RUNNING
            next_action = "OPEN_AUTO"
            _emit(WorkflowState.OPENING_AUTO, "Botão Auto localizado; enviando clique.")

            ok, msg = _dispatch_click(
                AutomationActionType.OPEN_AUTO,
                "forge.auto_button",
                snap,
                cap_ts,
                win,
                "Abrir menu de forja automática.",
                "Menu Auto visível.",
            )
            if not ok:
                steps["open_auto"] = StepStatus.FAILED
                return _emit(WorkflowState.ERROR, msg)

            if auth.mode == ExecutionMode.SIMULATION:
                steps["open_auto"] = StepStatus.PENDING
                next_action = "-"
                return _emit(
                    WorkflowState.COMPLETED,
                    "Simulação parcial concluída: 1ª ação simulada (OPEN_AUTO; fluxo completo requer execução no jogo).",
                )

            time.sleep(self._stabilization_delay_s)
            _emit(WorkflowState.VERIFYING_AUTO_MENU, "Confirmando abertura do menu Auto...")
            snap, cap_ts, win, err = self._capture_and_detect(profile, desired_rarity_id)
            if snap is None:
                steps["open_auto"] = StepStatus.INCONCLUSIVE
                return _emit(WorkflowState.ERROR, err)
            if snap.state != GameScreenState.AUTO_FORGE_MENU:
                steps["open_auto"] = StepStatus.INCONCLUSIVE
                return _emit(
                    WorkflowState.PAUSED,
                    f"Menu Auto não confirmado após clique (estado={snap.state.value}).",
                )
            steps["open_auto"] = StepStatus.CONFIRMED
        elif snap.state == GameScreenState.AUTO_FORGE_MENU:
            steps["identify_auto"] = StepStatus.CONFIRMED
            steps["open_auto"] = StepStatus.CONFIRMED
            if auth.mode == ExecutionMode.TEST_OPEN_AUTO:
                next_action = "-"
                return _emit(
                    WorkflowState.COMPLETED,
                    "Menu Auto já estava aberto; nenhuma ação foi necessária (nenhum clique enviado).",
                )
        else:
            steps["identify_auto"] = StepStatus.FAILED
            return _emit(
                WorkflowState.PAUSED,
                f"Estado inicial inesperado para forja: {snap.state.value}.",
            )

        # Marco D.1: Test individual - Open Auto ends here
        if auth.mode == ExecutionMode.TEST_OPEN_AUTO:
            next_action = "-"
            return _emit(
                WorkflowState.COMPLETED,
                "Teste individual 'Abrir Auto' concluído: clique enviado e menu confirmado visualmente.",
            )

        # Step 2: Rarity check & selection
        if desired_rarity_id:
            ok_p, was_paused = self._wait_if_paused(lambda s, r: _emit(s, r))
            if not ok_p:
                return _emit(WorkflowState.STOPPED, "Execução interrompida.")
            if was_paused:
                ok_f, fs, fm = self._wait_for_game_focus(auth, lambda s, r: _emit(s, r))
                if not ok_f:
                    return _emit(fs, fm)
                snap, cap_ts, win, err = self._capture_and_detect(profile, desired_rarity_id)
                if snap is None:
                    return _emit(WorkflowState.ERROR, err)

            steps["select_rarity"] = StepStatus.RUNNING
            _emit(WorkflowState.CHECKING_RARITY, f"Verificando raridade '{desired_rarity_id}'...")
            r_res = snap.rarity_result
            recognized_rarity = r_res.state.value if r_res else "UNKNOWN"

            if r_res is not None and r_res.state == RaritySelectorState.DESIRED_SELECTED:
                steps["select_rarity"] = StepStatus.CONFIRMED
                steps["confirm_rarity"] = StepStatus.CONFIRMED
            else:
                if (
                    r_res is not None
                    and r_res.state == RaritySelectorState.SELECTOR_CLOSED
                    and r_res.selector_box is not None
                ):
                    _emit(WorkflowState.OPENING_RARITY_SELECTOR, "Abrindo seletor de raridade...")
                    ok, msg = _dispatch_click(
                        AutomationActionType.OPEN_RARITY_SELECTOR,
                        "forge.rarity_selector",
                        snap,
                        cap_ts,
                        win,
                        "Abrir seletor de raridades.",
                        "Lista de raridades aberta.",
                    )
                    if not ok:
                        steps["select_rarity"] = StepStatus.FAILED
                        return _emit(WorkflowState.ERROR, msg)
                    if auth.mode == ExecutionMode.SIMULATION:
                        steps["select_rarity"] = StepStatus.PENDING
                        return _emit(
                            WorkflowState.COMPLETED,
                            "Simulação parcial concluída: abriria o seletor de raridade.",
                        )
                    for _poll in range(3):
                        if self._stopped or self._emergency_stop.is_triggered:
                            return _emit(WorkflowState.STOPPED, "Execução interrompida.")
                        time.sleep(self._stabilization_delay_s)
                        snap, cap_ts, win, err = self._capture_and_detect(
                            profile, desired_rarity_id
                        )
                        if snap is None:
                            return _emit(WorkflowState.ERROR, err)
                        r_res = snap.rarity_result
                        if r_res is not None and r_res.state in (
                            RaritySelectorState.DESIRED_AVAILABLE,
                            RaritySelectorState.DESIRED_SELECTED,
                        ):
                            break

                if r_res is not None and r_res.state == RaritySelectorState.DESIRED_SELECTED:
                    steps["select_rarity"] = StepStatus.CONFIRMED
                    steps["confirm_rarity"] = StepStatus.CONFIRMED
                else:
                    if (
                        r_res is None
                        or r_res.state != RaritySelectorState.DESIRED_AVAILABLE
                        or r_res.option_box is None
                    ):
                        steps["select_rarity"] = StepStatus.INCONCLUSIVE
                        return _emit(
                            WorkflowState.PAUSED,
                            r_res.reason if r_res else "Raridade desejada não localizada na lista.",
                        )

                    _emit(
                        WorkflowState.SELECTING_RARITY,
                        f"Selecionando '{r_res.desired_rarity_label}'...",
                    )
                    ok, msg = _dispatch_click(
                        AutomationActionType.SELECT_RARITY,
                        desired_rarity_id,
                        snap,
                        cap_ts,
                        win,
                        f"Selecionar raridade {r_res.desired_rarity_label}.",
                        "Raridade selecionada.",
                    )
                    if not ok:
                        steps["select_rarity"] = StepStatus.FAILED
                        return _emit(WorkflowState.ERROR, msg)

                    _emit(WorkflowState.VERIFYING_RARITY, "Confirmando raridade selecionada...")
                    for _poll in range(3):
                        if self._stopped or self._emergency_stop.is_triggered:
                            return _emit(WorkflowState.STOPPED, "Execução interrompida.")
                        time.sleep(self._stabilization_delay_s)
                        snap, cap_ts, win, err = self._capture_and_detect(
                            profile, desired_rarity_id
                        )
                        if snap is None or snap.rarity_result is None:
                            steps["confirm_rarity"] = StepStatus.INCONCLUSIVE
                            return _emit(
                                WorkflowState.PAUSED, err or "Falha ao confirmar raridade."
                            )
                        recognized_rarity = snap.rarity_result.state.value
                        if snap.rarity_result.state == RaritySelectorState.DESIRED_SELECTED:
                            break
                    if snap.rarity_result.state != RaritySelectorState.DESIRED_SELECTED:
                        steps["confirm_rarity"] = StepStatus.INCONCLUSIVE
                        return _emit(
                            WorkflowState.PAUSED,
                            f"Não consegui confirmar que a raridade {snap.rarity_result.desired_rarity_label} foi selecionada. Nenhum martelo foi consumido.",
                        )
                    steps["select_rarity"] = StepStatus.CONFIRMED
                    steps["confirm_rarity"] = StepStatus.CONFIRMED
        else:
            steps["select_rarity"] = StepStatus.CONFIRMED
            steps["confirm_rarity"] = StepStatus.CONFIRMED

        # Step 3: Max hammers selection & confirmation
        ok_p, was_paused = self._wait_if_paused(lambda s, r: _emit(s, r))
        if not ok_p:
            return _emit(WorkflowState.STOPPED, "Execução interrompida.")
        if was_paused:
            ok_f, fs, fm = self._wait_for_game_focus(auth, lambda s, r: _emit(s, r))
            if not ok_f:
                return _emit(fs, fm)
            snap, cap_ts, win, err = self._capture_and_detect(profile, desired_rarity_id)
            if snap is None:
                return _emit(WorkflowState.ERROR, err)

        steps["select_hammers"] = StepStatus.RUNNING
        _emit(WorkflowState.CHECKING_HAMMERS, "Verificando controle de martelos...")

        h_res = snap.hammer_result
        if h_res is not None and (h_res.selector_box is not None or h_res.is_dropdown_open):
            if not h_res.is_dropdown_open:
                _emit(WorkflowState.CHECKING_HAMMERS, "Abrindo seletor de martelos...")
                ok, msg = _dispatch_click(
                    AutomationActionType.OPEN_HAMMER_SELECTOR,
                    "forge.hammer_selector",
                    snap,
                    cap_ts,
                    win,
                    "Abrir lista de quantidades de martelos.",
                    "Lista de martelos aberta.",
                )
                if not ok:
                    steps["select_hammers"] = StepStatus.FAILED
                    return _emit(WorkflowState.ERROR, msg)
                if auth.mode == ExecutionMode.SIMULATION:
                    steps["select_hammers"] = StepStatus.PENDING
                    return _emit(
                        WorkflowState.COMPLETED,
                        "Simulação parcial concluída: abriria o seletor de martelos.",
                    )
                time.sleep(self._stabilization_delay_s)
                snap, cap_ts, win, err = self._capture_and_detect(profile, desired_rarity_id)
                if snap is None:
                    return _emit(WorkflowState.ERROR, err)
                h_res = snap.hammer_result

            if h_res is None or not h_res.is_dropdown_open:
                steps["select_hammers"] = StepStatus.INCONCLUSIVE
                return _emit(WorkflowState.PAUSED, "Lista de martelos não abriu após clique.")

            chosen_opt = None
            if (
                hammer_strategy == HammerStrategy.CUSTOM_QUANTITY
                and custom_hammer_quantity is not None
            ):
                if (
                    effective_hammer_limit is not None
                    and custom_hammer_quantity > effective_hammer_limit
                ):
                    steps["select_hammers"] = StepStatus.FAILED
                    return _emit(
                        WorkflowState.PAUSED,
                        f"Quantidade solicitada ({custom_hammer_quantity}) excede o saldo/limite autorizado ({effective_hammer_limit}).",
                    )
                for opt in h_res.options:
                    if opt.is_available and opt.quantity == custom_hammer_quantity:
                        chosen_opt = opt
                        break
                if chosen_opt is None:
                    steps["select_hammers"] = StepStatus.FAILED
                    return _emit(
                        WorkflowState.PAUSED,
                        f"Quantidade personalizada ({custom_hammer_quantity}) indisponível ou bloqueada na lista.",
                    )
            else:
                eligible = [
                    o
                    for o in h_res.options
                    if o.is_available
                    and o.quantity is not None
                    and o.quantity > 0
                    and (effective_hammer_limit is None or o.quantity <= effective_hammer_limit)
                ]
                if eligible:
                    chosen_opt = max(eligible, key=lambda o: o.quantity or 0)

            if chosen_opt is None:
                steps["select_hammers"] = StepStatus.FAILED
                return _emit(
                    WorkflowState.PAUSED,
                    "Nenhuma opção de martelos desbloqueada com quantidade numérica confirmada encontrada na lista.",
                )

            _emit(WorkflowState.SELECTING_MAX_HAMMERS, f"Selecionando {chosen_opt.label}...")
            cx, cy = chosen_opt.box.center
            opt_el_id = "forge.hammer_options_region"
            synth_el = ElementRecognitionResult(
                element_id=opt_el_id,
                friendly_name="Lista de martelos",
                status=RecognitionStatus.DETECTED,
                detected_box=chosen_opt.box,
                score=chosen_opt.confidence,
                reason=f"Derivado da lista de martelos: {chosen_opt.reason}",
                session_id=snap.session_id,
                frame_id=snap.frame_id,
            )
            req = AutomationActionRequest(
                action_id=f"act_{uuid.uuid4().hex[:10]}",
                action_type=AutomationActionType.SELECT_HAMMER_OPTION,
                target_element_id=opt_el_id,
                client_x=cx,
                client_y=cy,
                session_id=snap.session_id,
                frame_id=snap.frame_id,
                frame_captured_monotonic=cap_ts,
                profile_id=profile.profile_id,
                profile_revision=profile.updated_at,
                expected_state=snap.state.value,
                preconditions=("state=AUTO_FORGE_MENU", "hammer_dropdown=open"),
                expected_postcondition="Lista de martelos fechada com quantidade selecionada.",
                justification=f"Selecionar opção disponível: {chosen_opt.label}.",
                frame_client_left=win.geometry.client_left if win else None,
                frame_client_top=win.geometry.client_top if win else None,
                frame_monitor_name=win.monitor.name if (win and win.monitor) else None,
                frame_dpi=win.monitor.dpi_x if (win and win.monitor) else None,
            )
            ctx = ClickValidationContext(
                auth=auth,
                is_paused=self._paused,
                expected_identity=win.identity if win is not None else None,
                window_manager=self._window_manager,
                profile=profile,
                snapshot=snap,
                element_result=synth_el,
            )
            exec_res = self._executor.execute(req, ctx)
            last_action = (
                f"{AutomationActionType.SELECT_HAMMER_OPTION.value} ({exec_res.status.value})"
            )
            if exec_res.status not in (ActionExecutionStatus.SIMULATED, ActionExecutionStatus.SENT):
                steps["select_hammers"] = StepStatus.FAILED
                return _emit(WorkflowState.ERROR, exec_res.reason)

            time.sleep(self._stabilization_delay_s)
            _emit(WorkflowState.VERIFYING_MAX_HAMMERS, "Confirmando seleção de martelos...")
            snap, cap_ts, win, err = self._capture_and_detect(profile, desired_rarity_id)
            if snap is None or snap.hammer_result is None:
                steps["confirm_hammers"] = StepStatus.INCONCLUSIVE
                return _emit(WorkflowState.PAUSED, err or "Falha ao confirmar seleção de martelos.")
            if snap.hammer_result.is_dropdown_open or snap.hammer_result.selector_box is None:
                steps["confirm_hammers"] = StepStatus.INCONCLUSIVE
                return _emit(
                    WorkflowState.PAUSED,
                    "Lista de martelos permaneceu aberta ou seletor não confirmado; Iniciar bloqueado.",
                )
            if (
                snap.hammer_result.estimated_count is None
                or snap.hammer_result.estimated_count != chosen_opt.quantity
            ):
                steps["confirm_hammers"] = StepStatus.INCONCLUSIVE
                return _emit(
                    WorkflowState.PAUSED,
                    f"Quantidade lida ({snap.hammer_result.estimated_count}) não confirma "
                    f"{chosen_opt.quantity} martelo(s) após fechamento da lista; Iniciar bloqueado.",
                )
            expected_hammer_qty = chosen_opt.quantity
            steps["select_hammers"] = StepStatus.CONFIRMED
            steps["confirm_hammers"] = StepStatus.CONFIRMED
            selected_hammers = f"{chosen_opt.quantity} martelos (confirmado)"
        else:
            if self._executor.is_real_backend_enabled:
                steps["select_hammers"] = StepStatus.FAILED
                return _emit(
                    WorkflowState.PAUSED,
                    "Caminho legado (Botão Máximo) desabilitado para execução real; "
                    "calibre 'Seletor de martelos' e 'Lista de martelos'.",
                )
            if effective_hammer_limit is not None:
                steps["select_hammers"] = StepStatus.FAILED
                return _emit(
                    WorkflowState.PAUSED,
                    "Caminho legado (Botão Máximo) bloqueado quando há limite/orçamento configurado; "
                    "utilize a lista suspensa de martelos.",
                )
            max_res = snap.element_results.get("forge.hammer_max_button")
            if max_res is None or max_res.status != RecognitionStatus.DETECTED:
                steps["select_hammers"] = StepStatus.FAILED
                return _emit(WorkflowState.PAUSED, "Controle de martelos não localizado.")

            _emit(
                WorkflowState.SELECTING_MAX_HAMMERS, "Selecionando quantidade máxima de martelos..."
            )
            ok, msg = _dispatch_click(
                AutomationActionType.SELECT_MAX_HAMMERS,
                "forge.hammer_max_button",
                snap,
                cap_ts,
                win,
                "Selecionar quantidade máxima de martelos.",
                "Quantidade máxima confirmada.",
            )
            if not ok:
                steps["select_hammers"] = StepStatus.FAILED
                return _emit(WorkflowState.ERROR, msg)

            if auth.mode == ExecutionMode.SIMULATION:
                steps["select_hammers"] = StepStatus.PENDING
                return _emit(
                    WorkflowState.COMPLETED,
                    "Simulação parcial concluída até seleção máxima de martelos.",
                )

            time.sleep(self._stabilization_delay_s)
            _emit(WorkflowState.VERIFYING_MAX_HAMMERS, "Reavaliando estado dos martelos...")
            snap, cap_ts, win, err = self._capture_and_detect(profile, desired_rarity_id)
            if snap is None:
                return _emit(WorkflowState.ERROR, err)
            if snap.state == GameScreenState.NO_RESOURCES:
                steps["confirm_hammers"] = StepStatus.FAILED
                return _emit(WorkflowState.PAUSED, "Sem martelos disponíveis.")

            steps["select_hammers"] = StepStatus.CONFIRMED
            if not self._manual_hammer_confirmed:
                steps["confirm_hammers"] = StepStatus.INCONCLUSIVE
                selected_hammers = "Aguardando confirmação manual"
                _emit(
                    WorkflowState.WAITING_USER_CONFIRMATION,
                    "Confirme manualmente que a quantidade máxima de martelos está selecionada antes de Iniciar.",
                    manual_needed=True,
                    manual_prompt="Confirma que a quantidade máxima de martelos foi selecionada no jogo?",
                )
                self._confirm_event.wait(timeout=self._step_timeout_s)
                if (
                    not self._manual_hammer_confirmed
                    or self._stopped
                    or self._emergency_stop.is_triggered
                ):
                    return _emit(
                        WorkflowState.PAUSED,
                        "Confirmação manual de martelos não recebida; botão Iniciar bloqueado.",
                    )
                selected_hammers = "Confirmado manualmente"
                ok_f, fs, fm = self._wait_for_game_focus(auth, lambda s, r: _emit(s, r))
                if not ok_f:
                    return _emit(fs, fm)
                snap, cap_ts, win, err = self._capture_and_detect(profile, desired_rarity_id)
                if snap is None:
                    return _emit(WorkflowState.ERROR, err)
                if snap.state != GameScreenState.AUTO_FORGE_MENU:
                    return _emit(
                        WorkflowState.PAUSED,
                        f"Menu Auto não confirmado após retorno do foco ({snap.state.value}).",
                    )
                if desired_rarity_id and (
                    snap.rarity_result is None
                    or snap.rarity_result.state != RaritySelectorState.DESIRED_SELECTED
                ):
                    return _emit(
                        WorkflowState.PAUSED,
                        "Raridade alterada ou não confirmada após confirmação manual; Iniciar bloqueado.",
                    )
            else:
                selected_hammers = "Confirmado manualmente"
            steps["confirm_hammers"] = StepStatus.CONFIRMED

        # Step 4: Start Forge (single attempt, strict post-condition)
        ok_p, was_paused = self._wait_if_paused(lambda s, r: _emit(s, r))
        if not ok_p:
            return _emit(WorkflowState.STOPPED, "Execução interrompida.")
        if was_paused:
            ok_f, fs, fm = self._wait_for_game_focus(auth, lambda s, r: _emit(s, r))
            if not ok_f:
                return _emit(fs, fm)
            snap, cap_ts, win, err = self._capture_and_detect(profile, desired_rarity_id)
            if snap is None:
                return _emit(WorkflowState.ERROR, err)

        # Mandatory fresh capture immediately before START_FORGE
        ok_f, fs, fm = self._wait_for_game_focus(auth, lambda s, r: _emit(s, r))
        if not ok_f:
            return _emit(fs, fm)
        snap, cap_ts, win, err = self._capture_and_detect(profile, desired_rarity_id)
        if snap is None:
            return _emit(WorkflowState.ERROR, err)
        if snap.state != GameScreenState.AUTO_FORGE_MENU:
            return _emit(
                WorkflowState.PAUSED,
                f"Menu Auto não confirmado imediatamente antes de Iniciar ({snap.state.value}).",
            )
        if desired_rarity_id and (
            snap.rarity_result is None
            or snap.rarity_result.state != RaritySelectorState.DESIRED_SELECTED
        ):
            return _emit(
                WorkflowState.PAUSED,
                "Raridade desejada não confirmada no seletor fechado antes de Iniciar.",
            )

        if dry_prepare_only:
            next_action = "START_FORGE (bloqueado no teste de preparação)"
            return _emit(
                WorkflowState.COMPLETED,
                "Preparação completa validada sem consumir martelos (encerrado antes de Iniciar).",
            )
        if desired_rarity_id and (
            snap.rarity_result is None
            or snap.rarity_result.state != RaritySelectorState.DESIRED_SELECTED
        ):
            return _emit(
                WorkflowState.PAUSED,
                "Raridade não confirmada imediatamente antes de Iniciar.",
            )
        if snap.state == GameScreenState.NO_RESOURCES:
            return _emit(WorkflowState.PAUSED, "Sem martelos disponíveis antes de Iniciar.")
        if expected_hammer_qty is not None and (
            snap.hammer_result is None
            or snap.hammer_result.is_dropdown_open
            or snap.hammer_result.selector_box is None
            or snap.hammer_result.estimated_count != expected_hammer_qty
        ):
            return _emit(
                WorkflowState.PAUSED,
                f"Quantidade de martelos ou estado fechado do seletor divergiu antes de Iniciar "
                f"(esperado={expected_hammer_qty}, lido={snap.hammer_result.estimated_count if snap.hammer_result else None}).",
            )
        if expected_hammer_qty is not None and (
            effective_hammer_limit is not None and expected_hammer_qty > effective_hammer_limit
        ):
            return _emit(
                WorkflowState.PAUSED,
                f"Quantidade confirmada ({expected_hammer_qty}) excede o orçamento disponível ({effective_hammer_limit}).",
            )

        # Reserve budget BEFORE dispatching START_FORGE (not freed on inconclusive result)
        if expected_hammer_qty is not None:
            hammers_reserved += expected_hammer_qty

        steps["start_forge"] = StepStatus.RUNNING
        next_action = "START_FORGE"
        _emit(WorkflowState.STARTING_FORGE, "Acionando botão Iniciar (execução única)...")

        ok, msg = _dispatch_click(
            AutomationActionType.START_FORGE,
            "forge.start_button",
            snap,
            cap_ts,
            win,
            "Iniciar uma execução da forja automática.",
            "Forja iniciada.",
        )
        if not ok:
            steps["start_forge"] = StepStatus.FAILED
            return _emit(WorkflowState.ERROR, msg)

        forges_started += 1
        steps["start_forge"] = StepStatus.CONFIRMED
        _emit(WorkflowState.VERIFYING_FORGE_STARTED, "Confirmando início efetivo da forja...")
        snap_after = None
        err_after = ""
        for _poll in range(3):
            if self._stopped or self._emergency_stop.is_triggered:
                return _emit(WorkflowState.STOPPED, "Execução interrompida após Iniciar.")
            time.sleep(self._stabilization_delay_s)
            snap_after, _ts, _w, err_after = self._capture_and_detect(profile, desired_rarity_id)
            if snap_after is None:
                break
            if snap_after.state in (
                GameScreenState.EQUIPMENT_FOUND,
                GameScreenState.EQUIPMENT_COMPARISON,
            ):
                break
            if snap_after.state != GameScreenState.LOADING:
                break
        if snap_after is None:
            steps["confirm_started"] = StepStatus.INCONCLUSIVE
            return _emit(
                WorkflowState.PAUSED,
                f"Resultado pós-Iniciar inconclusivo ({err_after}); não repetir clique.",
            )

        if snap_after.state in (
            GameScreenState.EQUIPMENT_FOUND,
            GameScreenState.EQUIPMENT_COMPARISON,
        ):
            forges_confirmed += 1
            if expected_hammer_qty is not None:
                hammers_consumed += expected_hammer_qty
            steps["confirm_started"] = StepStatus.CONFIRMED
            next_action = "-"
            return _emit(
                WorkflowState.COMPLETED,
                f"Forja iniciada e confirmada visualmente (estado={snap_after.state.value}).",
            )

        steps["confirm_started"] = StepStatus.INCONCLUSIVE
        return _emit(
            WorkflowState.PAUSED,
            f"Resultado pós-Iniciar inconclusivo (estado={snap_after.state.value}); inspeção manual solicitada. Não repetir clique.",
        )

    def evaluate_and_handle_equipment(
        self,
        profile: CalibrationProfile,
        auth: AutomationAuthorization,
        desired_rarity_id: str | None = None,
    ) -> tuple[WorkflowState, str, str, int, int, int]:
        """Evaluate pending equipment (R0.1.0-E) with strict pre/post verification.

        Returns (state, reason, recommended_action, equipped_inc, sold_inc, waiting_inc).
        """
        ok_f, fs, fm = self._wait_for_game_focus(auth, lambda _s, _r: None)
        if not ok_f:
            return (fs, fm, "-", 0, 0, 0)

        snap, cap_ts, win, err = self._capture_and_detect(profile, desired_rarity_id)
        if snap is None:
            return (WorkflowState.ERROR, err, "-", 0, 0, 0)

        if snap.state == GameScreenState.EQUIPMENT_FOUND:
            if auth.equipment_policy == EquipmentPolicy.OBSERVE_ONLY:
                return (
                    WorkflowState.COMPLETED,
                    "Equipamento obtido observado (política: Somente observar).",
                    "Abrir comparação",
                    0,
                    0,
                    1,
                )
            el = snap.element_results.get("equipment.result_item")
            if el is None or el.detected_box is None:
                return (WorkflowState.PAUSED, "Equipamento sem caixa válida.", "-", 0, 0, 1)
            cx, cy = el.detected_box.center
            req = AutomationActionRequest(
                action_id=f"act_{uuid.uuid4().hex[:10]}",
                action_type=AutomationActionType.OPEN_EQUIPMENT,
                target_element_id="equipment.result_item",
                client_x=cx,
                client_y=cy,
                session_id=snap.session_id,
                frame_id=snap.frame_id,
                frame_captured_monotonic=cap_ts,
                profile_id=profile.profile_id,
                profile_revision=profile.updated_at,
                expected_state=snap.state.value,
                preconditions=("state=EQUIPMENT_FOUND",),
                expected_postcondition="Janela de comparação aberta.",
                justification="Abrir comparação do equipamento obtido.",
                frame_client_left=win.geometry.client_left if win else None,
                frame_client_top=win.geometry.client_top if win else None,
                frame_monitor_name=win.monitor.name if (win and win.monitor) else None,
                frame_dpi=win.monitor.dpi_x if (win and win.monitor) else None,
            )
            ctx = ClickValidationContext(
                auth=auth,
                is_paused=self._paused,
                expected_identity=win.identity if win else None,
                window_manager=self._window_manager,
                profile=profile,
                snapshot=snap,
                element_result=el,
            )
            res = self._executor.execute(req, ctx)
            if res.status not in (ActionExecutionStatus.SIMULATED, ActionExecutionStatus.SENT):
                return (WorkflowState.PAUSED, res.reason, "-", 0, 0, 1)
            time.sleep(self._stabilization_delay_s)
            snap, cap_ts, win, err = self._capture_and_detect(profile, desired_rarity_id)
            if snap is None or snap.state != GameScreenState.EQUIPMENT_COMPARISON:
                return (
                    WorkflowState.PAUSED,
                    err or "Comparação não confirmada após abrir equipamento.",
                    "-",
                    0,
                    0,
                    1,
                )

        if snap.state != GameScreenState.EQUIPMENT_COMPARISON:
            return (
                WorkflowState.PAUSED,
                f"Estado inesperado ao avaliar equipamento: {snap.state.value}.",
                "-",
                0,
                0,
                0,
            )

        ind = snap.indicator_result
        if ind is None:
            return (WorkflowState.PAUSED, "Indicador ausente na comparação.", "Pausar", 0, 0, 1)
        if (
            "equipment.comparison_indicator_region" in snap.element_results
            and ind.region_used is None
        ):
            return (
                WorkflowState.PAUSED,
                "Indicador fora da região de comparação do novo equipamento.",
                "Pausar",
                0,
                0,
                1,
            )

        if ind.classification == ArrowClassification.UPGRADE:
            rec_label = "Equipar (seta verde para cima)"
            if (
                auth.equipment_policy
                not in (EquipmentPolicy.AUTO_EQUIP, EquipmentPolicy.FULL_MANAGEMENT)
                or not auth.equip_authorized
            ):
                return (
                    WorkflowState.PAUSED,
                    f"Recomendado: {rec_label} (equipagem automática não autorizada).",
                    rec_label,
                    0,
                    0,
                    1,
                )
            act_type = AutomationActionType.EQUIP_ITEM
            el_id = "equipment.equip_button"
        elif ind.classification == ArrowClassification.DOWNGRADE:
            rec_label = "Vender (seta vermelha para baixo)"
            if (
                auth.equipment_policy
                not in (EquipmentPolicy.AUTO_SELL, EquipmentPolicy.FULL_MANAGEMENT)
                or not auth.sell_authorized
            ):
                return (
                    WorkflowState.PAUSED,
                    f"Recomendado: {rec_label} (venda automática não autorizada).",
                    rec_label,
                    0,
                    0,
                    1,
                )
            act_type = AutomationActionType.SELL_ITEM
            el_id = "equipment.sell_button"
        else:
            return (
                WorkflowState.PAUSED,
                f"Indicador ambíguo ou ausente ({ind.classification.value}); intervenção manual.",
                "Aguardar decisão manual",
                0,
                0,
                1,
            )

        btn_el = snap.element_results.get(el_id)
        if btn_el is None or btn_el.detected_box is None:
            return (WorkflowState.PAUSED, f"Botão '{el_id}' não localizado.", rec_label, 0, 0, 1)

        # Require consistent indicator across 2 consecutive captures before irreversible action
        time.sleep(min(0.05, self._stabilization_delay_s))
        snap2, cap_ts2, win2, err2 = self._capture_and_detect(profile, desired_rarity_id)
        if (
            snap2 is None
            or snap2.state != GameScreenState.EQUIPMENT_COMPARISON
            or snap2.indicator_result is None
            or snap2.indicator_result.classification != ind.classification
            or (
                "equipment.comparison_indicator_region" in snap2.element_results
                and snap2.indicator_result.region_used is None
            )
        ):
            return (
                WorkflowState.PAUSED,
                err2 or "Indicador inconsistente entre capturas consecutivas; ação bloqueada.",
                rec_label,
                0,
                0,
                1,
            )
        btn_el2 = snap2.element_results.get(el_id)
        if btn_el2 is None or btn_el2.detected_box is None:
            return (
                WorkflowState.PAUSED,
                f"Botão '{el_id}' ausente na revalidação.",
                rec_label,
                0,
                0,
                1,
            )
        snap, cap_ts, win, btn_el = snap2, cap_ts2, win2, btn_el2
        cx, cy = btn_el.detected_box.center
        req = AutomationActionRequest(
            action_id=f"act_{uuid.uuid4().hex[:10]}",
            action_type=act_type,
            target_element_id=el_id,
            client_x=cx,
            client_y=cy,
            session_id=snap.session_id,
            frame_id=snap.frame_id,
            frame_captured_monotonic=cap_ts,
            profile_id=profile.profile_id,
            profile_revision=profile.updated_at,
            expected_state=snap.state.value,
            preconditions=(f"indicator={ind.classification.value}",),
            expected_postcondition="Comparação encerrada.",
            justification=rec_label,
            frame_client_left=win.geometry.client_left if win else None,
            frame_client_top=win.geometry.client_top if win else None,
            frame_monitor_name=win.monitor.name if (win and win.monitor) else None,
            frame_dpi=win.monitor.dpi_x if (win and win.monitor) else None,
        )
        ctx = ClickValidationContext(
            auth=auth,
            is_paused=self._paused,
            expected_identity=win.identity if win else None,
            window_manager=self._window_manager,
            profile=profile,
            snapshot=snap,
            element_result=btn_el,
        )
        res = self._executor.execute(req, ctx)
        if res.status not in (ActionExecutionStatus.SIMULATED, ActionExecutionStatus.SENT):
            return (WorkflowState.PAUSED, res.reason, rec_label, 0, 0, 1)

        time.sleep(self._stabilization_delay_s)
        snap_after, _ts, _w, err_after = self._capture_and_detect(profile, desired_rarity_id)
        valid_post_states = (
            GameScreenState.FORGE_IDLE,
            GameScreenState.AUTO_FORGE_MENU,
            GameScreenState.NO_RESOURCES,
        )
        if snap_after is None or snap_after.state not in valid_post_states:
            st_lbl = snap_after.state.value if snap_after is not None else "NONE"
            return (
                WorkflowState.PAUSED,
                err_after
                or f"Resultado pós-ação não comprovado (estado={st_lbl}); não repetir clique.",
                rec_label,
                0,
                0,
                1,
            )

        if act_type == AutomationActionType.EQUIP_ITEM:
            return (
                WorkflowState.COMPLETED,
                "Equipamento equipado e confirmado.",
                rec_label,
                1,
                0,
                0,
            )
        return (WorkflowState.COMPLETED, "Equipamento vendido e confirmado.", rec_label, 0, 1, 0)

    def run_continuous(
        self,
        profile: CalibrationProfile,
        auth: AutomationAuthorization,
        desired_rarity_id: str | None = None,
        hammer_strategy: HammerStrategy = HammerStrategy.MAX_AVAILABLE,
        custom_hammer_quantity: int | None = None,
    ) -> ForgeWorkflowProgress:
        """Execute bounded continuous forge + equipment cycle (R0.1.0-L / R0.1.0-Z.1)."""
        run_id = f"cyc_{uuid.uuid4().hex[:8]}"
        t0 = time.monotonic()
        self._stopped = False
        self._paused = False
        self._resume_event.set()
        cycles = 0
        forges_started = 0
        forges_confirmed = 0
        hammers_reserved = 0
        hammers_consumed = 0
        eq_found = 0
        eq_equipped = 0
        eq_sold = 0
        eq_waiting = 0
        consecutive_failures = 0
        active_occurrence_key: tuple[str, str] | None = None
        forge_in_progress = False
        last_reason = "Ciclo contínuo iniciado."
        rec_action = "-"
        final_state = WorkflowState.COMPLETED

        def _emit_cyc(st: WorkflowState, msg: str) -> ForgeWorkflowProgress:
            nonlocal final_state, last_reason
            final_state = st
            last_reason = msg
            prog = ForgeWorkflowProgress(
                run_id=run_id,
                mode=auth.mode,
                state=st,
                elapsed_s=round(time.monotonic() - t0, 2),
                reason=msg,
                cycles_completed=cycles,
                forges_started=forges_started,
                forges_confirmed=forges_confirmed,
                hammers_reserved=hammers_reserved,
                hammers_consumed=hammers_consumed,
                equipments_found=eq_found,
                equipments_equipped=eq_equipped,
                equipments_sold=eq_sold,
                equipments_waiting=eq_waiting,
                recommended_action=rec_action,
            )
            if prog.state in (WorkflowState.PAUSED, WorkflowState.ERROR, WorkflowState.TIMEOUT):
                logger.warning(
                    "Evidência operacional [%s] | run=%s | última_ação=%s | próxima=%s | raridade=%s | martelos=%s | motivo=%s",
                    prog.state.value,
                    run_id,
                    prog.last_action,
                    prog.next_action,
                    prog.recognized_rarity,
                    prog.selected_hammers,
                    prog.reason,
                )
            if self._on_progress is not None:
                self._on_progress(prog)
            return prog

        while True:
            if self._stopped or self._emergency_stop.is_triggered:
                return _emit_cyc(WorkflowState.STOPPED, "Ciclo contínuo interrompido.")
            ok_p, _ = self._wait_if_paused(_emit_cyc)
            if not ok_p:
                return _emit_cyc(WorkflowState.STOPPED, "Ciclo contínuo interrompido.")
            if (time.monotonic() - t0) >= auth.max_duration_s:
                return _emit_cyc(WorkflowState.COMPLETED, "Tempo máximo de sessão atingido.")
            if (eq_equipped + eq_sold) >= auth.max_equipments:
                return _emit_cyc(
                    WorkflowState.COMPLETED,
                    f"Limite de equipamentos processados atingido ({auth.max_equipments}).",
                )

            ok_f, fs, fm = self._wait_for_game_focus(auth, _emit_cyc)
            if not ok_f:
                return _emit_cyc(fs, fm)

            snap, _ts, _w, err = self._capture_and_detect(profile, desired_rarity_id)
            if snap is None:
                consecutive_failures += 1
                if consecutive_failures >= 3:
                    return _emit_cyc(WorkflowState.ERROR, f"Falhas consecutivas: {err}")
                time.sleep(self._stabilization_delay_s)
                continue
            consecutive_failures = 0

            if snap.state in (
                GameScreenState.EQUIPMENT_FOUND,
                GameScreenState.EQUIPMENT_COMPARISON,
            ):
                forge_in_progress = False
                item_el = snap.element_results.get("equipment.result_item")
                if active_occurrence_key is None:
                    box_sig = (
                        f"{item_el.detected_box.x},{item_el.detected_box.y}"
                        if item_el and item_el.detected_box
                        else (
                            snap.indicator_result.classification.value
                            if snap.indicator_result
                            else "active"
                        )
                    )
                    active_occurrence_key = ("equipment", box_sig)
                    eq_found += 1
                    is_new_occ = True
                else:
                    is_new_occ = False

                if auth.equipment_policy == EquipmentPolicy.OBSERVE_ONLY:
                    if is_new_occ:
                        eq_waiting += 1
                    rec_action = "Somente observar (aguardando mudança visual)"
                    _emit_cyc(
                        WorkflowState.EVALUATING_EQUIPMENT,
                        "Equipamento observado; aguardando mudança visual ou ação manual.",
                    )
                    time.sleep(self._stabilization_delay_s)
                    continue

                st, msg, rec_a, inc_eq, inc_sell, inc_wait = self.evaluate_and_handle_equipment(
                    profile=profile,
                    auth=auth,
                    desired_rarity_id=desired_rarity_id,
                )
                rec_action = rec_a
                eq_equipped += inc_eq
                eq_sold += inc_sell
                if is_new_occ or inc_wait == 0:
                    eq_waiting += inc_wait
                if inc_eq > 0 or inc_sell > 0:
                    active_occurrence_key = None
                if st != WorkflowState.COMPLETED:
                    return _emit_cyc(st, msg)
                _emit_cyc(WorkflowState.EVALUATING_EQUIPMENT, msg)
                continue

            active_occurrence_key = None

            if snap.state == GameScreenState.NO_RESOURCES:
                forge_in_progress = False
                return _emit_cyc(WorkflowState.COMPLETED, "Encerrado: sem martelos disponíveis.")
            if snap.state == GameScreenState.LOADING:
                forge_in_progress = True
                _emit_cyc(
                    WorkflowState.VERIFYING_FORGE_STARTED, "Forja em andamento; aguardando..."
                )
                time.sleep(self._stabilization_delay_s)
                continue
            if snap.state in (GameScreenState.FORGE_IDLE, GameScreenState.AUTO_FORGE_MENU):
                if forge_in_progress:
                    return _emit_cyc(
                        WorkflowState.PAUSED,
                        "Forja anterior retornou ao menu sem confirmação de equipamento; ciclo pausado.",
                    )
                if cycles >= auth.max_cycles:
                    return _emit_cyc(
                        WorkflowState.COMPLETED,
                        f"Limite de ciclos atingido ({cycles}/{auth.max_cycles}).",
                    )
                if auth.max_total_hammers is not None and auth.max_total_hammers <= 0:
                    return _emit_cyc(
                        WorkflowState.PAUSED,
                        f"Orçamento total inválido ({auth.max_total_hammers}); informe um inteiro positivo.",
                    )
                if auth.max_hammer_limit is not None and auth.max_hammer_limit <= 0:
                    return _emit_cyc(
                        WorkflowState.PAUSED,
                        f"Limite por forja inválido ({auth.max_hammer_limit}); informe um inteiro positivo.",
                    )
                remaining_budget: int | None = None
                cycle_max_hammer_limit = auth.max_hammer_limit
                if auth.max_total_hammers is not None:
                    spent_or_reserved = max(hammers_consumed, hammers_reserved)
                    remaining_budget = auth.max_total_hammers - spent_or_reserved
                    if remaining_budget <= 0:
                        return _emit_cyc(
                            WorkflowState.COMPLETED,
                            f"Limite total de martelos da sessão atingido ({spent_or_reserved}/{auth.max_total_hammers}).",
                        )
                    cycle_max_hammer_limit = (
                        min(auth.max_hammer_limit, remaining_budget)
                        if auth.max_hammer_limit is not None
                        else remaining_budget
                    )
                single_auth = AutomationAuthorization(
                    mode=ExecutionMode.SINGLE_FORGE_RUN,
                    real_execution_authorized=auth.real_execution_authorized,
                    hammer_consumption_authorized=auth.hammer_consumption_authorized,
                    terms_confirmed=auth.terms_confirmed,
                    max_hammer_limit=cycle_max_hammer_limit,
                    max_total_hammers=remaining_budget,
                    authorized_profile_id=auth.authorized_profile_id,
                    authorized_rarity_id=auth.authorized_rarity_id,
                    authorized_session_id=auth.authorized_session_id,
                    authorized_hwnd=auth.authorized_hwnd,
                    authorized_pid=auth.authorized_pid,
                    require_hotkey=auth.require_hotkey,
                )
                res_prog = self.run(
                    profile=profile,
                    auth=single_auth,
                    desired_rarity_id=desired_rarity_id,
                    hammer_strategy=hammer_strategy,
                    custom_hammer_quantity=custom_hammer_quantity,
                    reset_flags=False,
                )
                forges_started += res_prog.forges_started
                forges_confirmed += res_prog.forges_confirmed
                hammers_reserved += res_prog.hammers_reserved
                hammers_consumed += res_prog.hammers_consumed
                cycles += 1
                if res_prog.state != WorkflowState.COMPLETED:
                    return _emit_cyc(res_prog.state, res_prog.reason)
                continue

            return _emit_cyc(
                WorkflowState.PAUSED,
                f"Tela inesperada ou não reconhecida ({snap.state.value}); ciclo pausado.",
            )
