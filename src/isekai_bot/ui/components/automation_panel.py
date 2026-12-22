"""Operational Forge Automation tab simplified in PT-BR (R0.1.0-D.2)."""

from __future__ import annotations

import contextlib
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

import customtkinter as ctk

from isekai_bot.automation.models import (
    EquipmentPolicy,
    ExecutionMode,
    ForgeReadinessReport,
    ForgeWorkflowProgress,
    HammerStrategy,
)
from isekai_bot.platform.windows.window_models import WindowInfo
from isekai_bot.safety.automation_guard import AutomationAuthorization
from isekai_bot.ui.components.action_button import ActionButton
from isekai_bot.ui.components.custom_dialogs import CustomConfirmDialog
from isekai_bot.ui.components.detection_overlay import DetectionOverlay
from isekai_bot.ui.components.diagnostic_field import DiagnosticField
from isekai_bot.ui.components.execution_status import ExecutionStatusCard
from isekai_bot.ui.components.section_card import SectionCard
from isekai_bot.ui.components.styled_dropdown import StyledDropdown
from isekai_bot.ui.controllers.automation_controller import (
    AutomationController,
    AutomationUiCallbacks,
)
from isekai_bot.ui.theme.tokens import ThemeTokens
from isekai_bot.vision.calibration.models import CalibrationProfile
from isekai_bot.vision.recognition.models import RecognitionStatus

_RARITY_LABELS: dict[str, str | None] = {
    "Lendário": "rarity.legendary",
    "Mítico": "rarity.mythic",
    "Sagrado": "rarity.sacred",
    "Nenhuma": None,
}

_HAMMER_STRATEGY_LABELS: dict[str, HammerStrategy] = {
    "Máximo disponível": HammerStrategy.MAX_AVAILABLE,
    "Quantidade personalizada": HammerStrategy.CUSTOM_QUANTITY,
}

_EQUIPMENT_POLICY_LABELS: dict[str, EquipmentPolicy] = {
    "Somente observar": EquipmentPolicy.OBSERVE_ONLY,
    "Recomendar ação": EquipmentPolicy.RECOMMEND_ONLY,
    "Equipar automaticamente": EquipmentPolicy.AUTO_EQUIP,
    "Vender automaticamente": EquipmentPolicy.AUTO_SELL,
    "Gerenciamento completo": EquipmentPolicy.FULL_MANAGEMENT,
}


class AutomationPanel(ctk.CTkFrame):
    """Main operational tab for single-run forge automation in PT-BR."""

    def __init__(
        self,
        master: ctk.CTkBaseClass,
        tokens: ThemeTokens,
        controller: AutomationController,
        get_active_profile: Callable[[], CalibrationProfile | None],
        get_connected_window: Callable[[], WindowInfo | None],
        stop_monitoring_if_active: Callable[[], None],
        on_toast: Callable[[str, str], None],
        on_detect_and_connect: Callable[[], None] | None = None,
        on_rarity_synced: Callable[[str], None] | None = None,
        on_open_calibration: Callable[[], None] | None = None,
        on_disconnect: Callable[[], None] | None = None,
        list_profiles: Callable[[], list[CalibrationProfile]] | None = None,
        on_select_profile: Callable[[str], None] | None = None,
        capture_preview_fn: Callable[[], tuple[object | None, str]] | None = None,
        recognize_preview_fn: Callable[[object], object | None] | None = None,
    ) -> None:
        super().__init__(master, fg_color="transparent")
        self._tokens = tokens
        self._controller = controller
        self._get_active_profile = get_active_profile
        self._get_connected_window = get_connected_window
        self._stop_monitoring = stop_monitoring_if_active
        self._on_toast = on_toast
        self._on_detect_and_connect = on_detect_and_connect
        self._on_rarity_synced = on_rarity_synced
        self._on_open_calibration = on_open_calibration
        self._on_disconnect = on_disconnect
        self._list_profiles = list_profiles
        self._on_select_profile = on_select_profile
        self._capture_preview_fn = capture_preview_fn
        self._recognize_preview_fn = recognize_preview_fn
        self._profile_label_to_id: dict[str, str] = {}
        self._preview_after_id: str | None = None
        self._preview_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="isekai-prev")
        self._preview_in_flight = False
        self._preview_generation = 0
        self._preview_context_key: tuple[str | None, int | None, str] = (None, None, "")
        self._cached_rarity_id: str = "rarity.legendary"
        self._live_preview_var = ctk.BooleanVar(value=False)
        self._show_boxes_var = ctk.BooleanVar(value=True)
        self._show_labels_var = ctk.BooleanVar(value=True)
        self._profile_var = ctk.StringVar(value="(Nenhum perfil)")

        self._rarity_var = ctk.StringVar(value="Lendário")
        self._hammer_strategy_var = ctk.StringVar(value="Máximo disponível")
        self._custom_qty_var = ctk.StringVar(value="")
        self._equipment_policy_var = ctk.StringVar(value="Recomendar ação")
        self._max_cycles_var = ctk.StringVar(value="10")
        self._max_total_hammers_var = ctk.StringVar(value="")
        self._delay_var = ctk.StringVar(value="600 ms")
        self._retries_var = ctk.StringVar(value="2")
        self._real_auth_var = ctk.BooleanVar(value=False)
        self._equip_auth_var = ctk.BooleanVar(value=False)
        self._sell_auth_var = ctk.BooleanVar(value=False)
        self._advanced_open = False

        self._last_readiness: ForgeReadinessReport | None = None

        self._build_ui(tokens)
        self._controller.bind_callbacks(
            AutomationUiCallbacks(
                on_progress=self._on_progress,
                on_readiness_updated=self._on_readiness_updated,
                on_running_changed=self._on_running_changed,
                on_message=self._on_toast,
                on_emergency_changed=self._on_emergency_changed,
            )
        )

    def _build_ui(self, t: ThemeTokens) -> None:
        self.grid_columnconfigure(0, weight=2)
        self.grid_columnconfigure(1, weight=3)
        self.grid_rowconfigure(1, weight=1)

        # Row 0: Emergency & Hotkey status banner
        banner = ctk.CTkFrame(
            self,
            fg_color=t.bg_secondary,
            border_width=1,
            border_color=t.border,
            corner_radius=t.radius_sm,
        )
        banner.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, t.pad_xs))

        self._banner_label = ctk.CTkLabel(
            banner,
            text=(
                f"Automação da Forja | {self._controller.emergency_stop.hotkey_status_message} "
                "(F8 interrompe novas ações, mas não cancela uma forja já iniciada pelo jogo)"
            ),
            font=(t.font_family, t.font_size_small, "bold"),
            text_color=t.text_primary,
        )
        self._banner_label.pack(side="left", padx=t.pad_md, pady=t.pad_xs)

        ActionButton(
            banner,
            text="PARADA DE EMERGÊNCIA (F8)",
            tokens=t,
            variant="danger",
            command=lambda: self._controller.emergency_stop.trigger(
                "Parada de emergência acionada pelo botão da interface."
            ),
            width=210,
        ).pack(side="right", padx=t.pad_xs, pady=t.pad_xs)

        # Left column: Connection + Config + Controls + Advanced
        left_scroll = ctk.CTkScrollableFrame(self, fg_color="transparent")
        left_scroll.grid(row=1, column=0, sticky="nsew", padx=(0, t.pad_sm))
        left_scroll.grid_columnconfigure(0, weight=1)

        # 1. Connection & Profile summary
        conn_card = SectionCard(left_scroll, "Conexão e perfil", t)
        conn_card.grid(row=0, column=0, sticky="ew", pady=(0, t.pad_sm))
        conn_card.body.grid_columnconfigure((0, 1), weight=1)

        self._conn_summary_label = ctk.CTkLabel(
            conn_card.body,
            text="Jogo: Desconectado | Perfil: (Nenhum)",
            font=(t.font_family, t.font_size_small),
            text_color=t.text_secondary,
            anchor="w",
            wraplength=360,
            justify="left",
        )
        self._conn_summary_label.grid(
            row=0, column=0, columnspan=2, sticky="ew", pady=(0, t.pad_xs)
        )

        if self._on_detect_and_connect is not None:
            ActionButton(
                conn_card.body,
                text="Detectar / Conectar",
                tokens=t,
                command=self._on_detect_and_connect,
            ).grid(row=1, column=0, sticky="ew", padx=(0, 4), pady=(0, t.pad_xs))

        self._btn_disconnect = ActionButton(
            conn_card.body,
            text="Desconectar",
            tokens=t,
            command=self._on_disconnect_clicked,
        )
        self._btn_disconnect.grid(row=1, column=1, sticky="ew", padx=(4, 0), pady=(0, t.pad_xs))
        self._btn_disconnect.configure(state="disabled")

        ctk.CTkLabel(conn_card.body, text="Perfil:", text_color=t.text_secondary).grid(
            row=2, column=0, sticky="w", pady=2
        )
        self._profile_dropdown = StyledDropdown(
            conn_card.body,
            tokens=t,
            variable=self._profile_var,
            values=["(Nenhum perfil)"],
            command=self._on_profile_chosen,
        )
        self._profile_dropdown.grid(row=2, column=1, sticky="ew", pady=2)

        if self._on_open_calibration is not None:
            self._btn_calibrate_missing = ActionButton(
                conn_card.body,
                text="Calibrar jogo",
                tokens=t,
                command=self._on_open_calibration,
            )
            self._btn_calibrate_missing.grid(
                row=3, column=0, columnspan=2, sticky="ew", pady=(t.pad_xs, 0)
            )

        # 2. Forge configuration
        cfg_card = SectionCard(left_scroll, "Configuração da forja", t)
        cfg_card.grid(row=1, column=0, sticky="ew", pady=(0, t.pad_sm))
        cfg_card.body.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(cfg_card.body, text="Raridade desejada:", text_color=t.text_secondary).grid(
            row=0, column=0, sticky="w", pady=2
        )
        StyledDropdown(
            cfg_card.body,
            tokens=t,
            variable=self._rarity_var,
            values=list(_RARITY_LABELS.keys()),
            command=self._on_rarity_selected,
        ).grid(row=0, column=1, sticky="ew", pady=2)

        ctk.CTkLabel(
            cfg_card.body, text="Estratégia de martelos:", text_color=t.text_secondary
        ).grid(row=1, column=0, sticky="w", pady=2)
        StyledDropdown(
            cfg_card.body,
            tokens=t,
            variable=self._hammer_strategy_var,
            values=list(_HAMMER_STRATEGY_LABELS.keys()),
            command=lambda _v: self._sync_custom_qty_state(),
        ).grid(row=1, column=1, sticky="ew", pady=2)

        ctk.CTkLabel(
            cfg_card.body, text="Quantidade personalizada:", text_color=t.text_secondary
        ).grid(row=2, column=0, sticky="w", pady=2)
        self._custom_qty_entry = ctk.CTkEntry(
            cfg_card.body,
            textvariable=self._custom_qty_var,
            placeholder_text="Ex.: 20",
            fg_color=t.bg_secondary,
            border_color=t.border,
        )
        self._custom_qty_entry.grid(row=2, column=1, sticky="ew", pady=2)
        self._custom_qty_entry.configure(state="disabled")

        ctk.CTkLabel(
            cfg_card.body, text="Política de equipamentos:", text_color=t.text_secondary
        ).grid(row=3, column=0, sticky="w", pady=2)
        StyledDropdown(
            cfg_card.body,
            tokens=t,
            variable=self._equipment_policy_var,
            values=list(_EQUIPMENT_POLICY_LABELS.keys()),
            command=lambda _v: self.refresh_readiness(),
        ).grid(row=3, column=1, sticky="ew", pady=2)

        ctk.CTkLabel(cfg_card.body, text="Máximo de ciclos:", text_color=t.text_secondary).grid(
            row=4, column=0, sticky="w", pady=2
        )
        ctk.CTkEntry(
            cfg_card.body,
            textvariable=self._max_cycles_var,
            placeholder_text="10",
            fg_color=t.bg_secondary,
            border_color=t.border,
        ).grid(row=4, column=1, sticky="ew", pady=2)

        ctk.CTkLabel(
            cfg_card.body, text="Limite total de martelos:", text_color=t.text_secondary
        ).grid(row=5, column=0, sticky="w", pady=2)
        ctk.CTkEntry(
            cfg_card.body,
            textvariable=self._max_total_hammers_var,
            placeholder_text="Opcional (ex.: 100)",
            fg_color=t.bg_secondary,
            border_color=t.border,
        ).grid(row=5, column=1, sticky="ew", pady=2)

        ctk.CTkCheckBox(
            cfg_card.body,
            text="Autorizo cliques reais nesta sessão (termos do jogo)",
            variable=self._real_auth_var,
            command=self._on_auth_toggled,
            text_color=t.warning,
        ).grid(row=6, column=0, columnspan=2, sticky="w", pady=(t.pad_sm, 2))

        ctk.CTkCheckBox(
            cfg_card.body,
            text="Autorizo equipar automaticamente (seta verde)",
            variable=self._equip_auth_var,
            text_color=t.text_secondary,
        ).grid(row=7, column=0, columnspan=2, sticky="w", pady=2)

        ctk.CTkCheckBox(
            cfg_card.body,
            text="Autorizo vender automaticamente (seta vermelha)",
            variable=self._sell_auth_var,
            text_color=t.warning,
        ).grid(row=8, column=0, columnspan=2, sticky="w", pady=2)

        # 3. Primary Controls
        ctrl_card = SectionCard(left_scroll, "Controles principais", t)
        ctrl_card.grid(row=2, column=0, sticky="ew", pady=(0, t.pad_sm))
        ctrl_card.body.grid_columnconfigure((0, 1), weight=1)

        self._btn_prepare_dry = ActionButton(
            ctrl_card.body,
            text="Preparar (sem consumir)",
            tokens=t,
            variant="secondary",
            command=self._on_prepare_without_consume,
        )
        self._btn_prepare_dry.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 4))

        self._btn_run_once = ActionButton(
            ctrl_card.body,
            text="Iniciar forja",
            tokens=t,
            variant="primary",
            command=self._on_run_forge_once,
        )
        self._btn_run_once.grid(row=1, column=0, sticky="ew", padx=(0, 4), pady=(0, 4))

        self._btn_run_continuous = ActionButton(
            ctrl_card.body,
            text="Ciclo contínuo",
            tokens=t,
            variant="primary",
            command=self._on_run_continuous,
        )
        self._btn_run_continuous.grid(row=1, column=1, sticky="ew", padx=(4, 0), pady=(0, 4))

        self._block_reason_label = ctk.CTkLabel(
            ctrl_card.body,
            text="",
            font=(t.font_family, t.font_size_small),
            text_color=t.warning,
            anchor="w",
            wraplength=360,
            justify="left",
        )
        self._block_reason_label.grid(
            row=2, column=0, columnspan=2, sticky="ew", pady=(0, t.pad_xs)
        )

        self._btn_pause = ActionButton(
            ctrl_card.body, text="Pausar", tokens=t, command=self._controller.pause
        )
        self._btn_pause.grid(row=3, column=0, sticky="ew", padx=(0, 4), pady=(0, t.pad_xs))

        self._btn_resume = ActionButton(
            ctrl_card.body, text="Retomar", tokens=t, command=self._controller.resume
        )
        self._btn_resume.grid(row=3, column=1, sticky="ew", padx=(4, 0), pady=(0, t.pad_xs))

        self._btn_stop = ActionButton(
            ctrl_card.body,
            text="Parar",
            tokens=t,
            variant="danger",
            command=lambda: self._controller.stop("Parado pelo usuário."),
        )
        self._btn_stop.grid(row=4, column=0, sticky="ew", padx=(0, 4), pady=(0, t.pad_xs))

        self._btn_reset_estop = ActionButton(
            ctrl_card.body,
            text="Rearmar segurança",
            tokens=t,
            command=self._on_reset_estop,
        )
        self._btn_reset_estop.grid(row=4, column=1, sticky="ew", padx=(4, 0), pady=(0, t.pad_xs))

        self._btn_confirm_hammers = ActionButton(
            ctrl_card.body,
            text="Confirmar martelos (Manual)",
            tokens=t,
            variant="primary",
            command=self._controller.confirm_manual_hammers,
        )
        self._btn_confirm_hammers.grid(
            row=5, column=0, columnspan=2, sticky="ew", pady=(0, t.pad_xs)
        )
        self._btn_confirm_hammers.configure(state="disabled")

        ActionButton(
            ctrl_card.body,
            text="Histórico de sessões",
            tokens=t,
            command=self._on_show_history,
        ).grid(row=6, column=0, columnspan=2, sticky="ew")

        # 4. Readiness & Advanced Settings (collapsed by default)
        self._btn_adv_toggle = ActionButton(
            left_scroll,
            text="Configurações avançadas e prontidão ▸",
            tokens=t,
            command=self._toggle_advanced,
        )
        self._btn_adv_toggle.grid(row=3, column=0, sticky="ew", pady=(0, t.pad_xs))

        self._adv_card = SectionCard(left_scroll, "Avançado, testes e prontidão", t)
        self._adv_card.body.grid_columnconfigure((0, 1), weight=1)

        ctk.CTkLabel(self._adv_card.body, text="Estabilização:", text_color=t.text_secondary).grid(
            row=0, column=0, sticky="w", pady=2
        )
        StyledDropdown(
            self._adv_card.body,
            tokens=t,
            variable=self._delay_var,
            values=["600 ms", "800 ms", "1000 ms"],
        ).grid(row=0, column=1, sticky="ew", pady=2)

        ctk.CTkLabel(
            self._adv_card.body, text="Tentativas máx.:", text_color=t.text_secondary
        ).grid(row=1, column=0, sticky="w", pady=2)
        StyledDropdown(
            self._adv_card.body,
            tokens=t,
            variable=self._retries_var,
            values=["1", "2"],
        ).grid(row=1, column=1, sticky="ew", pady=2)

        self._btn_sim_full = ActionButton(
            self._adv_card.body,
            text="Simular fluxo",
            tokens=t,
            command=self._on_simulate_full,
        )
        self._btn_sim_full.grid(row=2, column=0, sticky="ew", padx=(0, 4), pady=t.pad_xs)

        self._btn_test_auto = ActionButton(
            self._adv_card.body,
            text="Testar abertura do Auto",
            tokens=t,
            command=self._on_test_open_auto,
        )
        self._btn_test_auto.grid(row=2, column=1, sticky="ew", padx=(4, 0), pady=t.pad_xs)

        self._readiness_summary = ctk.CTkLabel(
            self._adv_card.body,
            text="Selecione um perfil para avaliar a prontidão.",
            font=(t.font_family, t.font_size_small),
            text_color=t.text_secondary,
            anchor="w",
            wraplength=360,
            justify="left",
        )
        self._readiness_summary.grid(row=3, column=0, columnspan=2, sticky="ew", pady=(0, t.pad_xs))

        self._readiness_items_frame = ctk.CTkFrame(self._adv_card.body, fg_color="transparent")
        self._readiness_items_frame.grid(row=4, column=0, columnspan=2, sticky="ew")
        self._readiness_items_frame.grid_columnconfigure(0, weight=1)

        # Right column: Live Preview + ExecutionStatusCard
        right_scroll = ctk.CTkScrollableFrame(self, fg_color="transparent")
        right_scroll.grid(row=1, column=1, sticky="nsew")
        right_scroll.grid_columnconfigure(0, weight=1)

        preview_card = SectionCard(right_scroll, "Visualização ao vivo do jogo", t)
        preview_card.grid(row=0, column=0, sticky="ew", pady=(0, t.pad_sm))
        preview_card.body.grid_columnconfigure(0, weight=1)

        pbar = ctk.CTkFrame(preview_card.body, fg_color="transparent")
        pbar.grid(row=0, column=0, sticky="ew", pady=(0, t.pad_xs))
        ctk.CTkCheckBox(
            pbar,
            text="Prévia ao vivo",
            variable=self._live_preview_var,
            command=self._on_toggle_live_preview,
        ).pack(side="left", padx=(0, t.pad_sm))
        ctk.CTkCheckBox(pbar, text="Caixas", variable=self._show_boxes_var).pack(
            side="left", padx=(0, t.pad_xs)
        )
        ctk.CTkCheckBox(pbar, text="Rótulos", variable=self._show_labels_var).pack(
            side="left", padx=(0, t.pad_xs)
        )
        ActionButton(
            pbar,
            text="Atualizar prévia",
            tokens=t,
            command=self._refresh_live_preview_once,
            width=125,
        ).pack(side="right")

        self._preview_meta_label = ctk.CTkLabel(
            preview_card.body,
            text="Backend: - | Resolução: - | Atualizado: -",
            font=(t.font_family, t.font_size_small),
            text_color=t.text_secondary,
            anchor="w",
        )
        self._preview_meta_label.grid(row=1, column=0, sticky="ew", pady=(0, t.pad_xs))

        self._live_overlay = DetectionOverlay(preview_card.body, t)
        self._live_overlay.configure(height=210)
        self._live_overlay.grid(row=2, column=0, sticky="ew")

        self._status_card = ExecutionStatusCard(right_scroll, t)
        self._status_card.grid(row=1, column=0, sticky="nsew")

    def _toggle_advanced(self) -> None:
        self._advanced_open = not self._advanced_open
        if self._advanced_open:
            self._adv_card.grid(row=4, column=0, sticky="ew")
            self._btn_adv_toggle.configure(text="Configurações avançadas e prontidão ▾")
        else:
            self._adv_card.grid_forget()
            self._btn_adv_toggle.configure(text="Configurações avançadas e prontidão ▸")

    def _desired_rarity_id(self) -> str | None:
        return _RARITY_LABELS.get(self._rarity_var.get())

    def set_selected_rarity_label(self, label: str) -> None:
        if label in _RARITY_LABELS and self._rarity_var.get() != label:
            self._rarity_var.set(label)
            self.refresh_readiness()

    def _on_rarity_selected(self, value: str) -> None:
        if self._on_rarity_synced is not None:
            self._on_rarity_synced(value)
        self.refresh_readiness()

    def _sync_custom_qty_state(self) -> None:
        strat = _HAMMER_STRATEGY_LABELS.get(
            self._hammer_strategy_var.get(), HammerStrategy.MAX_AVAILABLE
        )
        self._custom_qty_entry.configure(
            state="normal" if strat == HammerStrategy.CUSTOM_QUANTITY else "disabled"
        )

    def _on_auth_toggled(self) -> None:
        self.refresh_readiness()

    def _delay_seconds(self) -> float:
        raw = self._delay_var.get().split()[0]
        return (int(raw) / 1000.0) if raw.isdigit() else 0.6

    def revoke_real_authorization(self, reason: str = "") -> None:
        if self._real_auth_var.get():
            self._real_auth_var.set(False)
            if reason:
                self._on_toast(reason, "info")
        self.refresh_readiness()

    def _on_emergency_changed(self, _msg: str) -> None:
        if self._controller.emergency_stop.is_triggered:
            self._real_auth_var.set(False)
        self.refresh_readiness()

    def _on_reset_estop(self) -> None:
        self._controller.reset_emergency_stop()
        self.refresh_readiness()

    def _on_disconnect_clicked(self) -> None:
        if callable(self._on_disconnect):
            self._on_disconnect()
        self.revoke_real_authorization("Conexão encerrada; autorização real revogada.")

    def _on_profile_chosen(self, label: str) -> None:
        if self._controller.is_running:
            self._on_toast(
                "Não é possível trocar o perfil durante execução em andamento.", "warning"
            )
            self.refresh_readiness()
            return
        pid = self._profile_label_to_id.get(label)
        if pid and callable(self._on_select_profile):
            self._on_select_profile(pid)
            self.refresh_readiness()

    @property
    def cached_desired_rarity_id(self) -> str:
        """Thread-safe snapshot of the desired rarity captured on the UI thread."""
        return self._cached_rarity_id

    def shutdown_preview(self) -> None:
        """Cancel pending preview callbacks and shut down the preview worker pool."""
        self._preview_generation += 1
        if self._preview_after_id is not None:
            with contextlib.suppress(Exception):
                self.after_cancel(self._preview_after_id)
            self._preview_after_id = None
        self._preview_executor.shutdown(wait=False, cancel_futures=True)

    def _on_toggle_live_preview(self) -> None:
        if self._preview_after_id is not None:
            self.after_cancel(self._preview_after_id)
            self._preview_after_id = None
        if self._live_preview_var.get():
            self._refresh_live_preview_once()
            self._schedule_live_preview()
        else:
            self._preview_generation += 1

    def _schedule_live_preview(self) -> None:
        if not self._live_preview_var.get():
            return
        self._preview_after_id = self.after(1200, self._on_live_preview_tick)

    def _on_live_preview_tick(self) -> None:
        self._preview_after_id = None
        if not self._live_preview_var.get():
            return
        self._refresh_live_preview_once()
        self._schedule_live_preview()

    def _refresh_live_preview_once(self) -> None:
        if not callable(self._capture_preview_fn) or self._preview_in_flight:
            return
        prof = self._get_active_profile()
        win = self._get_connected_window()
        expected_pid = prof.profile_id if prof is not None else None
        expected_hwnd = win.identity.hwnd if win is not None else None
        expected_rarity = self.get_desired_rarity_id()
        self._cached_rarity_id = expected_rarity
        gen = self._preview_generation
        self._preview_in_flight = True

        def _worker() -> None:
            cap = None
            err = ""
            rec_err = ""
            snap = None
            try:
                cap, err = self._capture_preview_fn()
                if (
                    cap is not None
                    and getattr(cap, "is_success", False)
                    and callable(self._recognize_preview_fn)
                ):
                    try:
                        snap = self._recognize_preview_fn(cap)
                    except Exception as exc:
                        rec_err = str(exc)
            except Exception as exc:
                err = str(exc)

            def _apply() -> None:
                self._preview_in_flight = False
                if not self.winfo_exists() or gen != self._preview_generation:
                    return
                cur_p = self._get_active_profile()
                cur_w = self._get_connected_window()
                if (
                    (cur_p.profile_id if cur_p else None) != expected_pid
                    or (cur_w.identity.hwnd if cur_w else None) != expected_hwnd
                    or self.get_desired_rarity_id() != expected_rarity
                ):
                    return
                if cap is None or not getattr(cap, "is_success", False):
                    self._preview_meta_label.configure(
                        text=f"Prévia indisponível: {err or 'conecte ao jogo'}",
                        text_color=self._tokens.warning,
                    )
                    return
                backend = getattr(cap, "capture_backend", "MSS")
                ts = cap.timestamp.strftime("%H:%M:%S")
                if rec_err:
                    self._preview_meta_label.configure(
                        text=f"Backend: {backend} | Erro no reconhecimento: {rec_err} | {ts}",
                        text_color=self._tokens.error,
                    )
                else:
                    state_txt = f" | Tela: {snap.state.value}" if snap is not None else ""
                    det_count = (
                        sum(
                            1
                            for r in snap.element_results.values()
                            if r.status == RecognitionStatus.DETECTED
                        )
                        if snap is not None
                        else 0
                    )
                    elem_txt = f" | Elem: {det_count}" if snap is not None else ""
                    self._preview_meta_label.configure(
                        text=(
                            f"Backend: {backend} | {cap.width}x{cap.height}"
                            f"{state_txt}{elem_txt} | {ts}"
                        ),
                        text_color=self._tokens.text_secondary,
                    )
                self._live_overlay.render_frame(
                    cap.image_bgr,
                    snapshot=snap,
                    show_boxes=self._show_boxes_var.get(),
                    show_labels=self._show_labels_var.get(),
                )

            try:
                if self.winfo_exists():
                    self.after(0, _apply)
                else:
                    self._preview_in_flight = False
            except Exception:
                self._preview_in_flight = False

        self._preview_executor.submit(_worker)

    def refresh_readiness(self) -> None:
        profile = self._get_active_profile()
        win = self._get_connected_window()
        rarity_id = self.get_desired_rarity_id()
        self._cached_rarity_id = rarity_id
        ctx_key = (
            profile.profile_id if profile is not None else None,
            win.identity.hwnd if win is not None else None,
            rarity_id,
        )
        if ctx_key != self._preview_context_key:
            self._preview_context_key = ctx_key
            self._preview_generation += 1
        if callable(self._list_profiles):
            profiles = [p for p in self._list_profiles() if not p.archived]
            self._profile_label_to_id = {
                f"{p.name} ({p.client_width}x{p.client_height})": p.profile_id for p in profiles
            }
            vals = list(self._profile_label_to_id.keys()) or ["(Nenhum perfil)"]
            self._profile_dropdown.configure(values=vals)
            if profile is not None:
                lbl = f"{profile.name} ({profile.client_width}x{profile.client_height})"
                if lbl in self._profile_label_to_id:
                    self._profile_var.set(lbl)
            elif vals:
                self._profile_var.set(vals[0])
        dpi_info = f" | DPI={win.monitor.dpi_x}" if (win and win.monitor) else ""
        self._conn_summary_label.configure(
            text=(
                f"Jogo: {'Conectado (' + win.title + dpi_info + ')' if win else 'Desconectado'} | "
                f"Perfil: {profile.name if profile else '(Nenhum)'}"
            )
        )
        self._btn_disconnect.configure(state="normal" if win is not None else "disabled")
        self._profile_dropdown.configure(
            state="disabled" if self._controller.is_running else "normal"
        )
        self._status_card.update_context(
            connected=win is not None,
            real_authorized=self._real_auth_var.get(),
            profile_name=profile.name if profile else "(Nenhum)",
            desired_rarity=self._rarity_var.get(),
            estop_triggered=self._controller.emergency_stop.is_triggered,
        )
        policy = _EQUIPMENT_POLICY_LABELS.get(
            self._equipment_policy_var.get(), EquipmentPolicy.RECOMMEND_ONLY
        )
        self._controller.assess_readiness(
            profile,
            desired_rarity_id=self._desired_rarity_id(),
            equipment_policy=policy,
        )

    def _on_readiness_updated(self, report: ForgeReadinessReport) -> None:
        self._last_readiness = report
        self._readiness_summary.configure(
            text=f"Auto: {report.test_open_auto_reason}\nForja: {report.single_forge_reason}"
        )
        for child in self._readiness_items_frame.winfo_children():
            child.destroy()
        for idx, item in enumerate(report.items):
            f = DiagnosticField(self._readiness_items_frame, item.label_pt, self._tokens)
            f.grid(row=idx, column=0, sticky="ew")
            f.set_value(item.status_pt)
        self._sync_buttons()

    def _on_progress(self, progress: ForgeWorkflowProgress) -> None:
        self._status_card.update_progress(progress)
        self._btn_confirm_hammers.configure(
            state="normal" if progress.manual_confirmation_needed else "disabled"
        )

    def _on_running_changed(self, _running: bool) -> None:
        self._sync_buttons()

    def _sync_buttons(self) -> None:
        running = self._controller.is_running
        estop = self._controller.emergency_stop.is_triggered
        f8_ok = self._controller.emergency_stop.hotkey_registered
        has_win = self._get_connected_window() is not None
        has_prof = self._get_active_profile() is not None
        real_ok = self._real_auth_var.get()
        r = self._last_readiness

        cont_ok = r.single_forge_ready if r is not None else False
        cont_reason = r.single_forge_reason if r is not None else ""
        if r is not None and "CONTINUOUS_CYCLE" in r.mode_readiness:
            cont_ok, cont_reason = r.mode_readiness["CONTINUOUS_CYCLE"]

        f8_state = "Ativo" if f8_ok else "Indisponível"
        sec_state = "Bloqueado (emergência)" if estop else "Pronto (armada)"
        auth_state = "Pronto" if real_ok else "Aguardando configuração"
        auto_state = (
            "Pronto"
            if (r is not None and r.test_open_auto_ready)
            else f"Aguardando configuração ({r.test_open_auto_reason if r else 'sem perfil'})"
        )
        forge_state = (
            "Pronto"
            if (r is not None and r.single_forge_ready)
            else f"Aguardando configuração ({r.single_forge_reason if r else 'sem perfil'})"
        )
        cont_state = (
            "Pronto"
            if (r is not None and cont_ok)
            else f"Aguardando configuração ({cont_reason or 'sem perfil'})"
        )

        if estop:
            block_reason = "Bloqueado: parada de emergência acionada (clique em Rearmar segurança)."
        elif not has_win:
            block_reason = "Aguardando configuração: conecte a janela do jogo primeiro."
        elif not has_prof:
            block_reason = "Aguardando configuração: selecione um perfil de calibração."
        elif not f8_ok:
            block_reason = "Bloqueado: tecla global F8 não pôde ser registrada."
        elif not real_ok:
            block_reason = "Aguardando configuração: marque a autorização de cliques reais."
        elif r is not None and not r.test_open_auto_ready:
            block_reason = f"Testar Auto: {r.test_open_auto_reason}"
        elif r is not None and not r.single_forge_ready:
            block_reason = f"Testar Auto pronto! Para Iniciar forja: {r.single_forge_reason}"
        elif r is not None and not cont_ok:
            block_reason = f"Forja única pronta! Para Ciclo contínuo: {cont_reason}"
        else:
            block_reason = ""

        summary_hdr = (
            f"F8: {f8_state} | Segurança: {sec_state} | Autorização: {auth_state}\n"
            f"• Testar Auto: {auto_state}\n"
            f"• Forja única: {forge_state}\n"
            f"• Ciclo contínuo: {cont_state}"
        )
        self._block_reason_label.configure(
            text=(
                f"{block_reason}\n\n{summary_hdr}" if block_reason else f"Pronto.\n\n{summary_hdr}"
            ),
            text_color=self._tokens.warning if block_reason else self._tokens.success,
        )

        can_test_auto = (
            not running
            and not estop
            and f8_ok
            and has_win
            and has_prof
            and real_ok
            and (r is not None and r.test_open_auto_ready)
        )
        can_sim = not running and not estop and has_win and has_prof
        can_run_once = (
            not running
            and not estop
            and f8_ok
            and has_win
            and has_prof
            and real_ok
            and (r is not None and r.single_forge_ready)
        )
        can_run_cont = (
            not running and not estop and f8_ok and has_win and has_prof and real_ok and cont_ok
        )

        self._btn_test_auto.configure(state="normal" if can_test_auto else "disabled")
        self._btn_sim_full.configure(state="normal" if can_sim else "disabled")
        self._btn_run_once.configure(state="normal" if can_run_once else "disabled")
        self._btn_run_continuous.configure(state="normal" if can_run_cont else "disabled")
        self._btn_pause.configure(state="normal" if running else "disabled")
        self._btn_resume.configure(state="normal" if running else "disabled")
        self._btn_stop.configure(state="normal" if running else "disabled")
        self._btn_reset_estop.configure(state="normal" if estop else "disabled")

    def _on_show_history(self) -> None:
        records = self._controller.get_session_history()
        if not records:
            self._on_toast("Nenhuma sessão de automação registrada até o momento.", "info")
            return
        lines = [
            f"• [{r.ended_at}] {r.mode} | {r.final_state} | Ciclos={r.cycles_completed} | "
            f"Equip={r.equipments_equipped} Venda={r.equipments_sold} | {r.closure_reason}"
            for r in records[:8]
        ]
        CustomConfirmDialog.ask_confirm(
            self,
            self._tokens,
            "Histórico de Sessões (Últimas 8)",
            "\n".join(lines),
            confirm_label="Fechar",
        )

    def get_desired_rarity_id(self) -> str | None:
        return self._desired_rarity_id()

    def get_equipment_policy(self) -> EquipmentPolicy:
        return _EQUIPMENT_POLICY_LABELS.get(
            self._equipment_policy_var.get(), EquipmentPolicy.RECOMMEND_ONLY
        )

    @staticmethod
    def _parse_optional_positive_int(raw: str) -> tuple[int | None, bool]:
        cleaned = raw.strip()
        if not cleaned:
            return (None, True)
        try:
            val = int(cleaned)
        except ValueError:
            return (None, False)
        if val <= 0:
            return (None, False)
        return (val, True)

    def _parsed_max_total_hammers(self) -> int | None:
        val, ok = self._parse_optional_positive_int(self._max_total_hammers_var.get())
        return val if ok else None

    def _parsed_custom_qty(self) -> int | None:
        val, ok = self._parse_optional_positive_int(self._custom_qty_var.get())
        return val if ok else None

    def _parsed_max_cycles(self) -> int:
        raw = self._max_cycles_var.get().strip()
        with contextlib.suppress(ValueError):
            val = int(raw)
            if val > 0:
                return val
        return 10

    def _on_simulate_full(self) -> None:
        profile = self._get_active_profile()
        if profile is None:
            return
        self._stop_monitoring()
        auth = AutomationAuthorization(
            mode=ExecutionMode.SIMULATION,
            authorized_profile_id=profile.profile_id,
            authorized_rarity_id=self._desired_rarity_id(),
        )
        self._controller.start_workflow(
            profile=profile,
            auth=auth,
            desired_rarity_id=self._desired_rarity_id(),
            hammer_strategy=_HAMMER_STRATEGY_LABELS.get(
                self._hammer_strategy_var.get(), HammerStrategy.MAX_AVAILABLE
            ),
            custom_hammer_quantity=self._parsed_custom_qty(),
            stabilization_delay_s=self._delay_seconds(),
            max_attempts=int(self._retries_var.get()),
        )

    def _on_prepare_without_consume(self) -> None:
        profile = self._get_active_profile()
        win = self._get_connected_window()
        if profile is None or win is None or not self._real_auth_var.get():
            self._on_toast(
                "Conecte ao jogo, selecione um perfil e marque a autorização para preparar.",
                "warning",
            )
            return
        self._stop_monitoring()
        auth = AutomationAuthorization(
            mode=ExecutionMode.SINGLE_FORGE_RUN,
            real_execution_authorized=True,
            terms_confirmed=True,
            authorized_profile_id=profile.profile_id,
            authorized_rarity_id=self._desired_rarity_id(),
            authorized_session_id=win.identity.session_id,
            authorized_hwnd=win.identity.hwnd,
            authorized_pid=win.identity.pid,
            require_hotkey=True,
        )
        self._controller.start_workflow(
            profile=profile,
            auth=auth,
            desired_rarity_id=self._desired_rarity_id(),
            hammer_strategy=_HAMMER_STRATEGY_LABELS.get(
                self._hammer_strategy_var.get(), HammerStrategy.MAX_AVAILABLE
            ),
            custom_hammer_quantity=self._parsed_custom_qty(),
            stabilization_delay_s=self._delay_seconds(),
            max_attempts=int(self._retries_var.get()),
            dry_prepare_only=True,
        )

    def _on_test_open_auto(self) -> None:
        profile = self._get_active_profile()
        win = self._get_connected_window()
        if profile is None or win is None or not self._real_auth_var.get():
            return
        ok = CustomConfirmDialog.ask_confirm(
            self,
            self._tokens,
            "Confirmar Teste Individual — Abrir Auto",
            f"Perfil: {profile.name}\n"
            "Modo: Abrir Auto (1 clique real no botão Auto)\n"
            "Nenhuma raridade, martelo ou venda será acionada.\n\n"
            "Após confirmar, retorne à janela do jogo (o bot aguardará o foco sem forçar).\n"
            "Deseja prosseguir?",
            confirm_label="Executar teste",
        )
        if not ok:
            return
        self._stop_monitoring()
        auth = AutomationAuthorization(
            mode=ExecutionMode.TEST_OPEN_AUTO,
            real_execution_authorized=True,
            terms_confirmed=True,
            hammer_consumption_authorized=False,
            authorized_profile_id=profile.profile_id,
            authorized_session_id=win.identity.session_id or "",
            authorized_hwnd=win.identity.hwnd,
            authorized_pid=win.identity.pid,
            require_hotkey=True,
        )
        self._controller.start_workflow(
            profile=profile,
            auth=auth,
            desired_rarity_id=None,
            stabilization_delay_s=self._delay_seconds(),
            max_attempts=int(self._retries_var.get()),
        )

    def _on_run_forge_once(self) -> None:
        profile = self._get_active_profile()
        win = self._get_connected_window()
        if profile is None or win is None or not self._real_auth_var.get():
            return
        strat = _HAMMER_STRATEGY_LABELS.get(
            self._hammer_strategy_var.get(), HammerStrategy.MAX_AVAILABLE
        )
        custom_qty, qty_ok = self._parse_optional_positive_int(self._custom_qty_var.get())
        if not qty_ok or (strat == HammerStrategy.CUSTOM_QUANTITY and custom_qty is None):
            self._on_toast(
                "Quantidade personalizada inválida: informe um número inteiro positivo.", "error"
            )
            return
        max_total_hammers, budget_ok = self._parse_optional_positive_int(
            self._max_total_hammers_var.get()
        )
        if not budget_ok:
            self._on_toast(
                "Limite total de martelos inválido: informe um inteiro positivo ou deixe em branco.",
                "error",
            )
            return
        effective_max = (
            min(custom_qty, max_total_hammers)
            if (custom_qty is not None and max_total_hammers is not None)
            else (custom_qty if custom_qty is not None else max_total_hammers)
        )
        max_lbl = f"{effective_max} martelo(s)" if effective_max is not None else "Máximo do jogo"
        ok = CustomConfirmDialog.ask_confirm(
            self,
            self._tokens,
            "Confirmar Execução Única da Forja",
            f"Perfil: {profile.name}\n"
            f"Raridade desejada: {self._rarity_var.get()}\n"
            f"Estratégia de martelos: {self._hammer_strategy_var.get()}"
            f"{f' ({custom_qty})' if custom_qty is not None else ''}\n"
            f"Quantidade máxima efetivamente permitida: {max_lbl}\n"
            "AVISO: A forja poderá consumir martelos disponíveis no jogo.\n"
            "Nenhuma venda ou equipagem automática será realizada nesta etapa.\n\n"
            "Após confirmar, retorne à janela do jogo (o bot aguardará o foco).\n"
            "Confirma a autorização para executar a forja UMA única vez?",
            destructive=True,
            confirm_label="Autorizar e iniciar",
        )
        if not ok:
            return
        self._stop_monitoring()
        auth = AutomationAuthorization(
            mode=ExecutionMode.SINGLE_FORGE_RUN,
            real_execution_authorized=True,
            terms_confirmed=True,
            hammer_consumption_authorized=True,
            max_hammer_limit=effective_max,
            max_total_hammers=max_total_hammers,
            authorized_profile_id=profile.profile_id,
            authorized_rarity_id=self._desired_rarity_id(),
            authorized_session_id=win.identity.session_id or "",
            authorized_hwnd=win.identity.hwnd,
            authorized_pid=win.identity.pid,
            require_hotkey=True,
        )
        self._controller.start_workflow(
            profile=profile,
            auth=auth,
            desired_rarity_id=self._desired_rarity_id(),
            hammer_strategy=strat,
            custom_hammer_quantity=custom_qty,
            stabilization_delay_s=self._delay_seconds(),
            max_attempts=int(self._retries_var.get()),
        )

    def _on_run_continuous(self) -> None:
        profile = self._get_active_profile()
        win = self._get_connected_window()
        if profile is None or win is None or not self._real_auth_var.get():
            return
        strat = _HAMMER_STRATEGY_LABELS.get(
            self._hammer_strategy_var.get(), HammerStrategy.MAX_AVAILABLE
        )
        custom_qty, qty_ok = self._parse_optional_positive_int(self._custom_qty_var.get())
        if not qty_ok or (strat == HammerStrategy.CUSTOM_QUANTITY and custom_qty is None):
            self._on_toast(
                "Quantidade personalizada inválida: informe um número inteiro positivo.", "error"
            )
            return
        max_total_hammers, budget_ok = self._parse_optional_positive_int(
            self._max_total_hammers_var.get()
        )
        if not budget_ok:
            self._on_toast(
                "Limite total de martelos inválido: informe um inteiro positivo ou deixe em branco.",
                "error",
            )
            return
        policy = _EQUIPMENT_POLICY_LABELS.get(
            self._equipment_policy_var.get(), EquipmentPolicy.RECOMMEND_ONLY
        )
        max_cycles, cycles_ok = self._parse_optional_positive_int(self._max_cycles_var.get())
        if not cycles_ok or max_cycles is None:
            self._on_toast(
                "Máximo de ciclos inválido: informe um número inteiro positivo.", "error"
            )
            return
        equip_ok = self._equip_auth_var.get()
        sell_ok = self._sell_auth_var.get()
        effective_per_forge = (
            min(custom_qty, max_total_hammers)
            if (custom_qty is not None and max_total_hammers is not None)
            else (custom_qty if custom_qty is not None else max_total_hammers)
        )
        total_lbl = f"{max_total_hammers}" if max_total_hammers is not None else "Sem limite"
        per_forge_lbl = (
            f"{effective_per_forge}" if effective_per_forge is not None else "Máximo do jogo"
        )
        per_forge_lbl = (
            f"{effective_per_forge}" if effective_per_forge is not None else "Máximo do jogo"
        )
        ok = CustomConfirmDialog.ask_confirm(
            self,
            self._tokens,
            "Confirmar Ciclo Contínuo da Forja",
            f"Perfil: {profile.name}\n"
            f"Raridade desejada: {self._rarity_var.get()}\n"
            f"Política de equipamentos: {self._equipment_policy_var.get()}\n"
            f"Equipar automático: {'Sim' if equip_ok else 'Não'} | "
            f"Vender automático: {'Sim' if sell_ok else 'Não'}\n"
            f"Limite de ciclos: {max_cycles} | Orçamento total: {total_lbl} | "
            f"Máx. por forja: {per_forge_lbl}\n\n"
            "AVISO: O ciclo contínuo repetirá a forja e tratará equipamentos conforme autorizado.\n"
            "Pressione F8 a qualquer momento para parada de emergência.\n\n"
            "Após confirmar, retorne à janela do jogo (o bot aguardará o foco).\n"
            "Confirma a autorização para iniciar o ciclo contínuo?",
            destructive=True,
            confirm_label="Autorizar ciclo contínuo",
        )
        if not ok:
            return
        self._stop_monitoring()
        auth = AutomationAuthorization(
            mode=ExecutionMode.CONTINUOUS_CYCLE,
            real_execution_authorized=True,
            terms_confirmed=True,
            hammer_consumption_authorized=True,
            max_hammer_limit=custom_qty,
            max_total_hammers=max_total_hammers,
            authorized_profile_id=profile.profile_id,
            authorized_rarity_id=self._desired_rarity_id(),
            authorized_session_id=win.identity.session_id or "",
            authorized_hwnd=win.identity.hwnd,
            authorized_pid=win.identity.pid,
            require_hotkey=True,
            equipment_policy=policy,
            equip_authorized=equip_ok,
            sell_authorized=sell_ok,
            max_cycles=max_cycles,
        )
        self._controller.start_workflow(
            profile=profile,
            auth=auth,
            desired_rarity_id=self._desired_rarity_id(),
            hammer_strategy=strat,
            custom_hammer_quantity=custom_qty,
            stabilization_delay_s=self._delay_seconds(),
            max_attempts=int(self._retries_var.get()),
        )
