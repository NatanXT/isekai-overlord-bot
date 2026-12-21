"""Visual recognition and dry-run simulation tab panel (R0.1.0-C)."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from tkinter import filedialog

import customtkinter as ctk
import numpy as np

from isekai_bot.platform.windows.window_models import WindowInfo
from isekai_bot.ui.components.action_button import ActionButton
from isekai_bot.ui.components.custom_dialogs import CustomConfirmDialog
from isekai_bot.ui.components.detection_overlay import DetectionOverlay
from isekai_bot.ui.components.diagnostic_field import DiagnosticField
from isekai_bot.ui.components.section_card import SectionCard
from isekai_bot.ui.controllers.recognition_controller import (
    RecognitionController,
    RecognitionUiCallbacks,
)
from isekai_bot.ui.theme.tokens import ThemeTokens
from isekai_bot.vision.calibration.calibration_service import CalibrationService
from isekai_bot.vision.calibration.models import CalibrationProfile
from isekai_bot.vision.recognition.color_analyzer import ColorAnalyzer
from isekai_bot.vision.recognition.decision_engine import DecisionEngine
from isekai_bot.vision.recognition.game_state_detector import GameStateDetector
from isekai_bot.vision.recognition.models import (
    GameStateSnapshot,
    ProfileReadinessReport,
    ProposedActionDecision,
    RecognitionStatus,
)
from isekai_bot.vision.recognition.replay_runner import OfflineReplayRunner

_RARITY_DISPLAY_TO_ID: dict[str, str | None] = {
    "Lendário": "rarity.legendary",
    "Mítico": "rarity.mythic",
    "Sagrado": "rarity.sacred",
    "Nenhuma": None,
}


class RecognitionPanel(ctk.CTkFrame):
    """5th tab: dry-run visual recognition, state interpretation, and bounded monitoring."""

    def __init__(
        self,
        master: ctk.CTkBaseClass,
        tokens: ThemeTokens,
        controller: RecognitionController,
        calibration_service: CalibrationService,
        get_active_profile: Callable[[], CalibrationProfile | None],
        get_connected_window: Callable[[], WindowInfo | None],
        capture_live_bgr: Callable[[], np.ndarray | None],
        get_session_id: Callable[[], str],
        on_toast: Callable[[str, str], None],
        capture_live_with_reason: Callable[[], tuple[object | None, str | None, str]] | None = None,
        on_rarity_synced: Callable[[str], None] | None = None,
    ) -> None:
        super().__init__(master, fg_color="transparent")
        self._tokens = tokens
        self._controller = controller
        self._calibration_service = calibration_service
        self._get_active_profile = get_active_profile
        self._get_connected_window = get_connected_window
        self._capture_live_bgr = capture_live_bgr
        self._capture_live_with_reason = (
            capture_live_with_reason or self._fallback_capture_with_reason
        )
        self._get_session_id = get_session_id
        self._on_toast = on_toast
        self._on_rarity_synced = on_rarity_synced

        self._monitor_after_id: str | None = None
        self._interval_var = ctk.StringVar(value="1000 ms")
        self._rarity_var = ctk.StringVar(value="Lendário")

        self._build_ui(tokens)
        self._controller.bind_callbacks(
            RecognitionUiCallbacks(
                on_analysis_completed=self._on_analysis_completed,
                on_readiness_updated=self._on_readiness_updated,
                on_monitoring_changed=self._on_monitoring_changed,
                on_message=self._on_toast,
                on_results_invalidated=self._on_results_invalidated,
            )
        )

    def _fallback_capture_with_reason(self) -> tuple[object | None, str | None, str]:
        frame = self._capture_live_bgr()
        if frame is None:
            return (None, "Captura ao vivo indisponível.", self._get_session_id())
        return (frame, None, self._get_session_id())

    def _build_ui(self, t: ThemeTokens) -> None:
        self.grid_columnconfigure(0, weight=3)
        self.grid_columnconfigure(1, weight=2)
        self.grid_rowconfigure(2, weight=1)

        # Row 0: Permanent dry-run safety banner
        banner = ctk.CTkFrame(
            self,
            fg_color=t.toast_warning_bg,
            border_width=1,
            border_color=t.warning,
            corner_radius=t.radius_sm,
        )
        banner.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, t.pad_xs))
        ctk.CTkLabel(
            banner,
            text="MODO SIMULAÇÃO (DRY-RUN) — NENHUMA AÇÃO REAL SERÁ EXECUTADA NO JOGO",
            font=(t.font_family, t.font_size_small, "bold"),
            text_color=t.warning,
        ).pack(side="left", padx=t.pad_md, pady=t.pad_xs)

        self._readiness_label = ctk.CTkLabel(
            banner,
            text="Prontidão: selecione um perfil na aba Calibração visual",
            font=(t.font_family, t.font_size_small),
            text_color=t.text_primary,
        )
        self._readiness_label.pack(side="right", padx=t.pad_md, pady=t.pad_xs)

        # Row 1: Controls bar
        ctrl = ctk.CTkFrame(self, fg_color=t.surface, corner_radius=t.radius_sm)
        ctrl.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(0, t.pad_xs))

        ActionButton(
            ctrl,
            text="Analisar captura atual",
            tokens=t,
            variant="primary",
            command=self._on_analyze_live,
            width=165,
        ).pack(side="left", padx=t.pad_xs, pady=t.pad_xs)

        ActionButton(
            ctrl,
            text="Analisar imagem...",
            tokens=t,
            command=self._on_analyze_file,
            width=140,
        ).pack(side="left", padx=t.pad_xs, pady=t.pad_xs)

        ActionButton(
            ctrl,
            text="Replay offline...",
            tokens=t,
            command=self._on_replay_files,
            width=130,
        ).pack(side="left", padx=t.pad_xs, pady=t.pad_xs)

        self._btn_monitor = ActionButton(
            ctrl,
            text="Iniciar monitoramento",
            tokens=t,
            command=self._on_toggle_monitor,
            width=165,
        )
        self._btn_monitor.pack(side="left", padx=t.pad_xs, pady=t.pad_xs)

        ctk.CTkLabel(
            ctrl,
            text="Intervalo:",
            font=(t.font_family, t.font_size_small),
            text_color=t.text_secondary,
        ).pack(side="left", padx=(t.pad_sm, 4))
        ctk.CTkOptionMenu(
            ctrl,
            variable=self._interval_var,
            values=["1000 ms", "1500 ms", "2000 ms"],
            width=100,
            fg_color=t.bg_secondary,
            button_color=t.surface_elevated,
        ).pack(side="left", padx=(0, t.pad_sm))

        ctk.CTkLabel(
            ctrl,
            text="Raridade:",
            font=(t.font_family, t.font_size_small),
            text_color=t.text_secondary,
        ).pack(side="left", padx=(t.pad_xs, 4))
        ctk.CTkOptionMenu(
            ctrl,
            variable=self._rarity_var,
            values=list(_RARITY_DISPLAY_TO_ID.keys()),
            command=self._on_rarity_changed,
            width=195,
            fg_color=t.bg_secondary,
            button_color=t.surface_elevated,
        ).pack(side="left", padx=(0, t.pad_xs))

        # Row 2 Left: Detection Overlay
        self._overlay = DetectionOverlay(self, t)
        self._overlay.grid(row=2, column=0, sticky="nsew", padx=(0, t.pad_sm))

        # Row 2 Right: Scrollable Diagnostics
        right_scroll = ctk.CTkScrollableFrame(self, fg_color="transparent")
        right_scroll.grid(row=2, column=1, sticky="nsew")
        right_scroll.grid_columnconfigure(0, weight=1)

        state_card = SectionCard(right_scroll, "Estado interpretado", t)
        state_card.grid(row=0, column=0, sticky="ew", pady=(0, t.pad_sm))
        state_card.body.grid_columnconfigure(0, weight=1)

        self._state_fields: dict[str, DiagnosticField] = {}
        for idx, (k, label) in enumerate(
            [
                ("source", "Origem"),
                ("screen_state", "Estado da tela"),
                ("compat", "Compatibilidade"),
                ("rarity", "Seletor de raridade"),
                ("hammers", "Martelos"),
                ("duration", "Tempo de análise"),
                ("reason", "Motivo"),
                ("missing", "Não calibrados"),
            ]
        ):
            f = DiagnosticField(state_card.body, label, t)
            f.grid(row=idx, column=0, sticky="ew")
            self._state_fields[k] = f

        decision_card = SectionCard(right_scroll, "Decisão simulada (Dry-Run)", t)
        decision_card.grid(row=1, column=0, sticky="ew", pady=(0, t.pad_sm))
        decision_card.body.grid_columnconfigure(0, weight=1)

        self._decision_fields: dict[str, DiagnosticField] = {}
        for idx, (k, label) in enumerate(
            [
                ("action", "Ação proposta"),
                ("target", "Elemento alvo"),
                ("pause", "Requer pausa"),
                ("reason", "Justificativa"),
                ("guard", "Bloqueio / Escopo"),
            ]
        ):
            f = DiagnosticField(decision_card.body, label, t)
            f.grid(row=idx, column=0, sticky="ew")
            self._decision_fields[k] = f

        ind_card = SectionCard(right_scroll, "Indicador de comparação", t)
        ind_card.grid(row=2, column=0, sticky="ew", pady=(0, t.pad_sm))
        ind_card.body.grid_columnconfigure(0, weight=1)

        self._ind_fields: dict[str, DiagnosticField] = {}
        for idx, (k, label) in enumerate(
            [
                ("class", "Classificação"),
                ("ratios", "Verde / Vermelho"),
                ("scores", "Templates (Up / Down)"),
                ("reason", "Detalhe"),
            ]
        ):
            f = DiagnosticField(ind_card.body, label, t)
            f.grid(row=idx, column=0, sticky="ew")
            self._ind_fields[k] = f

        elem_card = SectionCard(right_scroll, "Elementos analisados", t)
        elem_card.grid(row=3, column=0, sticky="ew")
        elem_card.body.grid_columnconfigure(0, weight=1)

        self._elements_box = ctk.CTkTextbox(
            elem_card.body,
            height=170,
            fg_color=t.bg_secondary,
            text_color=t.text_primary,
            font=(t.font_mono, t.font_size_small),
            wrap="word",
        )
        self._elements_box.grid(row=0, column=0, sticky="ew")
        self._elements_box.configure(state="disabled")

    def _selected_rarity(self) -> str | None:
        return _RARITY_DISPLAY_TO_ID.get(self._rarity_var.get())

    def set_selected_rarity_label(self, label: str) -> None:
        if label in _RARITY_DISPLAY_TO_ID and self._rarity_var.get() != label:
            self._rarity_var.set(label)

    def _on_rarity_changed(self, value: str) -> None:
        if self._on_rarity_synced is not None:
            self._on_rarity_synced(value)
        self._controller.invalidate_session("Raridade configurada alterada.")

    def _on_analyze_live(self) -> None:
        profile = self._get_active_profile()
        if profile is None:
            self._on_toast("Selecione um perfil de calibração antes de analisar.", "warning")
            return
        win = self._get_connected_window()
        if win is None:
            self._on_toast("Conecte-se ao jogo antes de analisar a captura ao vivo.", "warning")
            return
        self._controller.inspect_readiness(profile, window=win)
        self._controller.analyze_live_async(
            capture_with_reason_fn=self._capture_live_with_reason,
            profile=profile,
            source_label="Captura ao vivo",
            get_window_fn=self._get_connected_window,
            selected_rarity_element_id=self._selected_rarity(),
        )

    def _on_analyze_file(self) -> None:
        profile = self._get_active_profile()
        if profile is None:
            self._on_toast("Selecione um perfil de calibração antes de analisar.", "warning")
            return
        chosen = filedialog.askopenfilename(
            title="Selecionar imagem para simular reconhecimento",
            filetypes=[("Imagens", "*.png *.jpg *.jpeg *.bmp")],
        )
        if not chosen:
            return
        try:
            bgr = self._calibration_service.load_reference_image(Path(chosen))
        except Exception as exc:
            self._on_toast(f"Falha ao carregar imagem: {exc}", "error")
            return
        self._controller.inspect_readiness(profile)
        self._controller.analyze_frame_async(
            frame_bgr=bgr,
            profile=profile,
            source_label=f"OFFLINE: {Path(chosen).name}",
            session_id="offline",
            window=None,
            selected_rarity_element_id=self._selected_rarity(),
            is_offline=True,
        )

    def _on_replay_files(self) -> None:
        profile = self._get_active_profile()
        if profile is None:
            self._on_toast("Selecione um perfil antes de executar replay offline.", "warning")
            return
        paths = filedialog.askopenfilenames(
            title="Selecionar sequência de imagens para Replay Offline",
            filetypes=[("Imagens", "*.png;*.jpg;*.jpeg;*.bmp")],
        )
        if not paths:
            return
        import cv2

        frames: list[tuple[str, np.ndarray]] = []
        for p in paths:
            img = cv2.imread(p, cv2.IMREAD_COLOR)
            if img is not None:
                frames.append((Path(p).name, img))
        if not frames:
            self._on_toast("Nenhuma imagem válida foi carregada.", "warning")
            return
        rec = self._controller.recognition_service
        runner = OfflineReplayRunner(GameStateDetector(rec, ColorAnalyzer()), DecisionEngine())
        reports = runner.run_frames(frames, profile, desired_rarity_id=self._selected_rarity())
        summary = "\n".join(
            f"{r.index + 1}. {r.source_label}: estado={r.detected_state.value} | "
            f"proposta={r.proposed_action.value} ({r.duration_ms:.1f} ms)"
            for r in reports
        )
        CustomConfirmDialog.ask_confirm(
            self,
            self._tokens,
            f"Replay Offline ({len(reports)} quadro(s))",
            summary,
            confirm_label="Fechar",
        )

    def _on_toggle_monitor(self) -> None:
        if self._controller.is_monitoring:
            self._controller.stop_monitoring("Monitoramento interrompido pelo usuário.")
            return
        profile = self._get_active_profile()
        win = self._get_connected_window()
        if profile is None or win is None:
            self._on_toast(
                "Conecte o jogo e selecione um perfil ativo para iniciar o monitoramento.",
                "warning",
            )
            return
        self._controller.inspect_readiness(profile, window=win)
        self._controller.start_monitoring()
        self._schedule_next_tick()

    def _schedule_next_tick(self) -> None:
        if self._monitor_after_id is not None:
            self.after_cancel(self._monitor_after_id)
            self._monitor_after_id = None
        if not self._controller.is_monitoring:
            return
        raw = self._interval_var.get().split()[0]
        delay_ms = max(500, int(raw)) if raw.isdigit() else 1000
        self._monitor_after_id = self.after(delay_ms, self._on_monitor_tick)

    def _on_monitor_tick(self) -> None:
        self._monitor_after_id = None
        if not self._controller.is_monitoring:
            return
        profile = self._get_active_profile()
        win = self._get_connected_window()
        if profile is None or win is None:
            self._controller.stop_monitoring(
                "Monitoramento encerrado: jogo ou perfil indisponível."
            )
            return
        self._controller.analyze_live_async(
            capture_with_reason_fn=self._capture_live_with_reason,
            profile=profile,
            source_label="Monitoramento contínuo",
            get_window_fn=self._get_connected_window,
            selected_rarity_element_id=self._selected_rarity(),
        )
        self._schedule_next_tick()

    def _on_monitoring_changed(self, active: bool, message: str) -> None:
        self._btn_monitor.configure(
            text="Parar monitoramento" if active else "Iniciar monitoramento"
        )
        if not active and self._monitor_after_id is not None:
            self.after_cancel(self._monitor_after_id)
            self._monitor_after_id = None
        self._on_toast(message, "info")

    def _on_results_invalidated(self, reason: str) -> None:
        self._overlay.clear()
        self._state_fields["screen_state"].set_value("OBSOLETO")
        self._state_fields["reason"].set_value(reason)
        self._decision_fields["action"].set_value("PAUSE")
        self._decision_fields["reason"].set_value(reason)

    def _on_readiness_updated(self, report: ProfileReadinessReport | None) -> None:
        if report is None:
            self._readiness_label.configure(text="Prontidão: nenhum perfil selecionado")
            self._state_fields["missing"].set_value("-")
            return
        self._readiness_label.configure(text=report.summary_pt)
        unready = (
            report.missing_elements + report.needs_review_elements + report.disabled_only_elements
        )
        self._state_fields["missing"].set_value(
            ", ".join(unready) if unready else "Todos os elementos MVP calibrados"
        )

    def _on_analysis_completed(
        self,
        frame_bgr: np.ndarray,
        snapshot: GameStateSnapshot,
        decision: ProposedActionDecision,
        source_label: str,
    ) -> None:
        self._overlay.set_result(frame_bgr, snapshot, decision)

        source_tag = f"{source_label} [OFFLINE]" if snapshot.is_offline else source_label
        self._state_fields["source"].set_value(source_tag)
        self._state_fields["screen_state"].set_value(snapshot.state.value)
        compat_label = (
            f"Compatível ({snapshot.compatibility_status})"
            if snapshot.is_compatible
            else f"BLOQUEADO ({snapshot.compatibility_status})"
        )
        self._state_fields["compat"].set_value(compat_label)
        if snapshot.rarity_result is not None:
            self._state_fields["rarity"].set_value(
                f"{snapshot.rarity_result.state.value} — {snapshot.rarity_result.reason}"
            )
        else:
            self._state_fields["rarity"].set_value("-")
        if snapshot.hammer_result is not None:
            h = snapshot.hammer_result
            cnt_txt = str(h.estimated_count) if h.estimated_count is not None else "Pendente"
            self._state_fields["hammers"].set_value(
                f"Máx: {'Sim' if h.max_button_detected else 'Não'} | "
                f"Região: {'Sim' if h.quantity_region_present else 'Não'} | Qtd: {cnt_txt}"
            )
        else:
            self._state_fields["hammers"].set_value("-")
        self._state_fields["duration"].set_value(f"{snapshot.duration_ms:.1f} ms")
        self._state_fields["reason"].set_value(snapshot.reason)

        self._decision_fields["action"].set_value(decision.action.value)
        self._decision_fields["target"].set_value(decision.target_element_id or "-")
        self._decision_fields["pause"].set_value("Sim" if decision.requires_pause else "Não")
        self._decision_fields["reason"].set_value(decision.reason)
        self._decision_fields["guard"].set_value(decision.execution_blocked_reason)

        ind = snapshot.indicator_result
        if ind is not None:
            self._ind_fields["class"].set_value(ind.classification.value)
            self._ind_fields["ratios"].set_value(
                f"V: {ind.green_ratio:.3f} | R: {ind.red_ratio:.3f}"
            )
            self._ind_fields["scores"].set_value(
                f"Up: {ind.up_score:.2f} | Down: {ind.down_score:.2f}"
            )
            self._ind_fields["reason"].set_value(ind.reason)
        else:
            for field in self._ind_fields.values():
                field.set_value("-")

        lines: list[str] = []
        for eid, res in snapshot.element_results.items():
            if res.status == RecognitionStatus.NOT_CALIBRATED:
                continue
            lines.append(
                f"[{res.status.value}] {eid} | score={res.score:.3f} (lim={res.threshold:.2f}) | {res.reason}"
            )
        if not lines:
            lines.append("Nenhum elemento calibrado avaliado neste perfil.")
        self._elements_box.configure(state="normal")
        self._elements_box.delete("1.0", "end")
        self._elements_box.insert("1.0", "\n".join(lines))
        self._elements_box.configure(state="disabled")
