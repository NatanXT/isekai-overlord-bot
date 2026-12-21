"""Execution status and 8-step forge progress widget for the Automation tab."""

from __future__ import annotations

import customtkinter as ctk

from isekai_bot.automation.models import ForgeWorkflowProgress, StepStatus, WorkflowState
from isekai_bot.ui.components.diagnostic_field import DiagnosticField
from isekai_bot.ui.components.section_card import SectionCard
from isekai_bot.ui.theme.tokens import ThemeTokens

_STEP_LABELS_PT: tuple[tuple[str, str], ...] = (
    ("identify_auto", "1. Identificar Auto"),
    ("open_auto", "2. Abrir Auto"),
    ("select_rarity", "3. Selecionar raridade"),
    ("confirm_rarity", "4. Confirmar raridade"),
    ("select_hammers", "5. Selecionar martelos"),
    ("confirm_hammers", "6. Confirmar martelos"),
    ("start_forge", "7. Iniciar forja"),
    ("confirm_started", "8. Confirmar início"),
)

_STATE_LABELS_PT: dict[WorkflowState, str] = {
    WorkflowState.IDLE: "Ocioso",
    WorkflowState.PREFLIGHT_CHECK: "Procurando o botão Auto",
    WorkflowState.READY: "Pronto para executar",
    WorkflowState.WAITING_FOR_GAME_FOCUS: "Aguardando foco no jogo",
    WorkflowState.OPENING_AUTO: "Abrindo menu Auto",
    WorkflowState.VERIFYING_AUTO_MENU: "Confirmando menu Auto",
    WorkflowState.CHECKING_RARITY: "Verificando raridade",
    WorkflowState.OPENING_RARITY_SELECTOR: "Abrindo lista de raridades",
    WorkflowState.SELECTING_RARITY: "Selecionando raridade",
    WorkflowState.VERIFYING_RARITY: "Confirmando raridade",
    WorkflowState.CHECKING_HAMMERS: "Verificando martelos",
    WorkflowState.SELECTING_MAX_HAMMERS: "Selecionando quantidade",
    WorkflowState.VERIFYING_MAX_HAMMERS: "Confirmando quantidade",
    WorkflowState.WAITING_USER_CONFIRMATION: "Aguardando confirmação manual",
    WorkflowState.READY_TO_START_FORGE: "Pronto para iniciar",
    WorkflowState.STARTING_FORGE: "Iniciando forja",
    WorkflowState.VERIFYING_FORGE_STARTED: "Confirmando início da forja",
    WorkflowState.FORGE_STARTED: "Forja iniciada",
    WorkflowState.COMPLETED: "Finalizado",
    WorkflowState.PAUSED: "Pausado",
    WorkflowState.STOPPED: "Execução interrompida",
    WorkflowState.TIMEOUT: "Tempo esgotado",
    WorkflowState.ERROR: "Execução bloqueada / Erro",
}

_STATUS_PT: dict[StepStatus, str] = {
    StepStatus.PENDING: "Pendente",
    StepStatus.RUNNING: "Em execução",
    StepStatus.CONFIRMED: "Confirmado",
    StepStatus.INCONCLUSIVE: "Inconclusivo",
    StepStatus.FAILED: "Falha",
    StepStatus.INTERRUPTED: "Interrompido",
}


class ExecutionStatusCard(SectionCard):
    """Displays live workflow state, step-by-step progress, and safety status."""

    def __init__(self, master: ctk.CTkBaseClass, tokens: ThemeTokens) -> None:
        super().__init__(master, "Estado de execução e progresso", tokens)
        self._tokens = tokens
        self.body.grid_columnconfigure(0, weight=1)

        self._fields: dict[str, DiagnosticField] = {}
        for idx, (key, label) in enumerate(
            [
                ("conn", "Conexão"),
                ("auth", "Autorização real"),
                ("estop", "Parada de emergência"),
                ("profile", "Perfil ativo"),
                ("rarity_cfg", "Raridade desejada"),
                ("rarity_rec", "Raridade reconhecida"),
                ("hammers", "Martelos"),
                ("stage", "Etapa atual"),
                ("last_act", "Última ação"),
                ("next_act", "Próxima ação"),
                ("rec_act", "Recomendação"),
                ("counters", "Ciclos / Equipamentos"),
                ("elapsed", "Tempo"),
                ("reason", "Motivo / Pausa"),
            ]
        ):
            f = DiagnosticField(self.body, label, tokens)
            f.grid(row=idx, column=0, sticky="ew")
            self._fields[key] = f

        ctk.CTkLabel(
            self.body,
            text="Progresso operacional",
            font=(tokens.font_family, tokens.font_size_small, "bold"),
            text_color=tokens.text_secondary,
            anchor="w",
        ).grid(row=15, column=0, sticky="ew", pady=(tokens.pad_sm, 2))

        self._step_fields: dict[str, DiagnosticField] = {}
        for idx, (key, label) in enumerate(_STEP_LABELS_PT, start=16):
            sf = DiagnosticField(self.body, label, tokens)
            sf.grid(row=idx, column=0, sticky="ew")
            sf.set_value("Pendente")
            self._step_fields[key] = sf

    def update_context(
        self,
        connected: bool,
        real_authorized: bool,
        profile_name: str,
        desired_rarity: str,
        estop_triggered: bool = False,
    ) -> None:
        self._fields["conn"].set_value("Conectado" if connected else "Desconectado")
        self._fields["auth"].set_value(
            "Autorizada (sessão atual)" if real_authorized else "Desabilitada (Simulação)"
        )
        self._fields["estop"].set_value("ACIONADA (bloqueada)" if estop_triggered else "Pronta")
        self._fields["profile"].set_value(profile_name or "(Nenhum)")
        self._fields["rarity_cfg"].set_value(desired_rarity)

    def update_progress(self, progress: ForgeWorkflowProgress) -> None:
        stage_pt = _STATE_LABELS_PT.get(progress.state, progress.state.value)
        mode_pt = "Simulação" if progress.mode.value == "SIMULATION" else "Execução real"
        self._fields["stage"].set_value(f"{stage_pt} ({mode_pt})")
        self._fields["last_act"].set_value(progress.last_action)
        self._fields["next_act"].set_value(progress.next_action)
        self._fields["rarity_rec"].set_value(progress.recognized_rarity)
        self._fields["hammers"].set_value(progress.selected_hammers)
        self._fields["elapsed"].set_value(f"{progress.elapsed_s:.2f} s")
        self._fields["rec_act"].set_value(progress.recommended_action)
        self._fields["counters"].set_value(
            f"Ciclos: {progress.cycles_completed} | Obtidos: {progress.equipments_found} | "
            f"Equip.: {progress.equipments_equipped} | Vend.: {progress.equipments_sold} | "
            f"Aguard.: {progress.equipments_waiting}"
        )
        self._fields["reason"].set_value(progress.reason)

        for key, field in self._step_fields.items():
            st = progress.steps.get(key, StepStatus.PENDING)
            field.set_value(_STATUS_PT.get(st, st.value))
