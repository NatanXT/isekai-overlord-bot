"""Guided step-by-step visual calibration view in PT-BR (R0.1.0-Z.6)."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable

import customtkinter as ctk
import cv2
import numpy as np
from PIL import Image, ImageTk

from isekai_bot.platform.windows.window_models import WindowInfo
from isekai_bot.ui.components.action_button import ActionButton
from isekai_bot.ui.components.calibration_canvas import CalibrationCanvas
from isekai_bot.ui.components.styled_dropdown import StyledDropdown
from isekai_bot.ui.controllers.calibration_controller import CalibrationController
from isekai_bot.ui.theme.tokens import ThemeTokens
from isekai_bot.vision.calibration.guided_wizard import (
    JOURNEY_STATE_LABELS_PT,
    QUICK_SCREEN_STEPS,
    GuidedJourneyManager,
    JourneyStep,
    JourneyStepState,
)
from isekai_bot.vision.calibration.models import CalibrationProfile, SamplePolarity
from isekai_bot.vision.calibration.smart_suggester import SmartCalibrationSuggester
from isekai_bot.vision.recognition.models import RecognitionStatus
from isekai_bot.vision.recognition.recognition_service import RecognitionService
from isekai_bot.vision.screen_capture import is_frame_black


class GuidedCalibrationView(ctk.CTkFrame):
    """Default user-friendly guided calibration mode inside the Calibration tab."""

    def __init__(
        self,
        master: ctk.CTkBaseClass,
        tokens: ThemeTokens,
        controller: CalibrationController,
        journey_manager: GuidedJourneyManager,
        notify_toast: Callable[[str, str], None] | None = None,
        get_connected_window: Callable[[], WindowInfo | None] | None = None,
        capture_live_with_reason: Callable[[], tuple[np.ndarray | None, str, str]] | None = None,
        on_profile_select_requested: Callable[[str], None] | None = None,
        on_new_profile: Callable[[], None] | None = None,
        on_rename_profile: Callable[[], None] | None = None,
        on_duplicate_profile: Callable[[], None] | None = None,
        on_return_to_automation: Callable[[], None] | None = None,
        get_desired_rarity_id: Callable[[], str | None] | None = None,
        recognition_service: RecognitionService | None = None,
    ) -> None:
        super().__init__(master, fg_color="transparent")
        self._tokens = tokens
        self._ctrl = controller
        self._journey = journey_manager
        self._notify_toast = notify_toast
        self._get_connected_window = get_connected_window
        self._capture_live_with_reason = capture_live_with_reason
        self._on_profile_select_requested = on_profile_select_requested
        self._on_new_profile = on_new_profile
        self._on_rename_profile = on_rename_profile
        self._on_duplicate_profile = on_duplicate_profile
        self._on_return_to_automation = on_return_to_automation
        self._get_desired_rarity_id = get_desired_rarity_id
        self._recognition_service = recognition_service
        self._suggester = SmartCalibrationSuggester()

        self._step_index = 0
        self._active_element_id: str = QUICK_SCREEN_STEPS[0].element_id
        self._screen_elem_map: dict[str, str] = {}
        self._screen_elem_var = ctk.StringVar(value="")
        self._saving_in_flight = False
        self._profile_labels: dict[str, CalibrationProfile] = {}
        self._profile_var = ctk.StringVar(value="Nenhum perfil")
        self._step_map: dict[str, int] = {}
        self._step_var = ctk.StringVar(value=QUICK_SCREEN_STEPS[0].title_pt)
        self._countdown_var = ctk.StringVar(value="3s")
        self._countdown_job: str | None = None
        self._countdown_remaining = 0
        self._captured_groups: dict[str, tuple[np.ndarray, str]] = {}
        self._preview_photo: ImageTk.PhotoImage | None = None

        self.grid_columnconfigure(0, weight=3)
        self.grid_columnconfigure(1, weight=2)
        self.grid_rowconfigure(2, weight=1)
        self._build_ui(tokens)
        self.bind("<F9>", lambda _e: self._on_capture_now())

    def _build_ui(self, t: ThemeTokens) -> None:
        # Row 0: Shared profile bar + readiness pills
        top = ctk.CTkFrame(self, fg_color=t.bg_secondary, corner_radius=t.radius_md)
        top.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, t.pad_xs))
        top.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(
            top,
            text="Perfil:",
            font=(t.font_family, t.font_size_body, "bold"),
            text_color=t.text_primary,
        ).grid(row=0, column=0, padx=(t.pad_sm, 4), pady=t.pad_xs)

        self._profile_dropdown = StyledDropdown(
            top,
            tokens=t,
            values=["Nenhum perfil"],
            variable=self._profile_var,
            command=self._on_profile_changed,
            width=240,
        )
        self._profile_dropdown.grid(row=0, column=1, sticky="w", padx=4, pady=t.pad_xs)

        btn_row = ctk.CTkFrame(top, fg_color="transparent")
        btn_row.grid(row=0, column=2, padx=t.pad_sm, pady=t.pad_xs)
        ActionButton(
            btn_row,
            tokens=t,
            text="Novo",
            variant="secondary",
            width=68,
            command=lambda: self._on_new_profile() if callable(self._on_new_profile) else None,
        ).pack(side="left", padx=2)
        ActionButton(
            btn_row,
            tokens=t,
            text="Renomear",
            variant="secondary",
            width=84,
            command=lambda: (
                self._on_rename_profile() if callable(self._on_rename_profile) else None
            ),
        ).pack(side="left", padx=2)
        ActionButton(
            btn_row,
            tokens=t,
            text="Duplicar",
            variant="secondary",
            width=78,
            command=lambda: (
                self._on_duplicate_profile() if callable(self._on_duplicate_profile) else None
            ),
        ).pack(side="left", padx=2)

        self._readiness_label = ctk.CTkLabel(
            top,
            text="Prontidão: Auto (Pendente) | Forja (Pendente) | Equipamentos (Pendente)",
            font=(t.font_family, t.font_size_small),
            text_color=t.text_secondary,
            anchor="w",
        )
        self._readiness_label.grid(
            row=1, column=0, columnspan=3, sticky="ew", padx=t.pad_sm, pady=(0, t.pad_xs)
        )

        # Row 1: Step selector & progress
        step_bar = ctk.CTkFrame(self, fg_color=t.surface, corner_radius=t.radius_md)
        step_bar.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(0, t.pad_xs))
        step_bar.grid_columnconfigure(1, weight=1)

        step_opts: list[str] = []
        for idx, s in enumerate(self._journey._steps):
            self._step_map[s.title_pt] = idx
            step_opts.append(s.title_pt)

        self._step_dropdown = StyledDropdown(
            step_bar,
            tokens=t,
            values=step_opts,
            variable=self._step_var,
            command=self._on_step_dropdown,
            width=300,
        )
        self._step_dropdown.grid(row=0, column=0, padx=t.pad_sm, pady=t.pad_xs, sticky="w")

        self._step_state_badge = ctk.CTkLabel(
            step_bar,
            text="Não iniciado",
            font=(t.font_family, t.font_size_small, "bold"),
            text_color=t.info,
            anchor="w",
        )
        self._step_state_badge.grid(row=0, column=1, padx=t.pad_sm, pady=t.pad_xs, sticky="w")

        self._progress_bar = ctk.CTkProgressBar(step_bar, width=160, height=10)
        self._progress_bar.grid(row=0, column=2, padx=t.pad_sm, pady=t.pad_xs, sticky="e")
        self._progress_bar.set(0.0)

        # Row 2 Col 0: Interactive Canvas
        canvas_card = ctk.CTkFrame(self, fg_color=t.bg_secondary, corner_radius=t.radius_md)
        canvas_card.grid(row=2, column=0, sticky="nsew", padx=(0, t.pad_xs))
        canvas_card.grid_rowconfigure(1, weight=1)
        canvas_card.grid_columnconfigure(0, weight=1)

        cap_bar = ctk.CTkFrame(canvas_card, fg_color="transparent")
        cap_bar.grid(row=0, column=0, sticky="ew", padx=t.pad_xs, pady=t.pad_xs)
        ActionButton(
            cap_bar,
            tokens=t,
            text="Capturar jogo (F9)",
            variant="primary",
            width=140,
            command=self._on_capture_now,
        ).pack(side="left", padx=2)
        self._btn_countdown = ActionButton(
            cap_bar,
            tokens=t,
            text="Contagem",
            variant="secondary",
            width=95,
            command=self._on_start_countdown,
        )
        self._btn_countdown.pack(side="left", padx=2)
        StyledDropdown(
            cap_bar,
            tokens=t,
            values=["3s", "5s"],
            variable=self._countdown_var,
            width=64,
        ).pack(side="left", padx=2)
        self._btn_reuse = ActionButton(
            cap_bar,
            tokens=t,
            text="Reutilizar captura",
            variant="secondary",
            width=130,
            command=self._on_reuse_capture,
        )
        self._btn_reuse.pack(side="left", padx=2)
        self._btn_suggest = ActionButton(
            cap_bar,
            tokens=t,
            text="Sugerir região",
            variant="secondary",
            width=118,
            command=self._on_suggest_roi,
        )
        self._btn_suggest.pack(side="left", padx=2)

        self._canvas = CalibrationCanvas(
            canvas_card,
            tokens=t,
            on_roi_changed=self._on_canvas_roi_changed,
        )
        self._canvas.grid(row=1, column=0, sticky="nsew", padx=t.pad_xs, pady=(0, t.pad_xs))

        # Row 2 Col 1: Instructions + Preview + Validation + Navigation
        right = ctk.CTkFrame(self, fg_color=t.bg_secondary, corner_radius=t.radius_md)
        right.grid(row=2, column=1, sticky="nsew")
        right.grid_columnconfigure(0, weight=1)
        right.grid_rowconfigure(4, weight=1)

        self._title_label = ctk.CTkLabel(
            right,
            text="",
            font=(t.font_family, t.font_size_section, "bold"),
            text_color=t.text_primary,
            anchor="w",
            wraplength=340,
            justify="left",
        )
        self._title_label.grid(row=0, column=0, sticky="ew", padx=t.pad_md, pady=(t.pad_sm, 2))

        self._instruction_label = ctk.CTkLabel(
            right,
            text="",
            font=(t.font_family, t.font_size_body),
            text_color=t.text_primary,
            anchor="w",
            wraplength=340,
            justify="left",
        )
        self._instruction_label.grid(
            row=1, column=0, sticky="ew", padx=t.pad_md, pady=(0, t.pad_xs)
        )

        self._screen_elem_dropdown = StyledDropdown(
            right,
            tokens=t,
            values=[""],
            variable=self._screen_elem_var,
            command=self._on_screen_element_chosen,
        )
        self._screen_elem_dropdown.grid(row=2, column=0, sticky="ew", padx=t.pad_md, pady=(0, 4))

        self._hint_label = ctk.CTkLabel(
            right,
            text="",
            font=(t.font_family, t.font_size_small),
            text_color=t.text_secondary,
            anchor="w",
            wraplength=340,
            justify="left",
        )
        self._hint_label.grid(row=3, column=0, sticky="ew", padx=t.pad_md, pady=(0, t.pad_xs))

        prev_frame = ctk.CTkFrame(
            right, fg_color=t.bg_primary, corner_radius=t.radius_sm, height=120
        )
        prev_frame.grid(row=4, column=0, sticky="ew", padx=t.pad_md, pady=t.pad_xs)
        prev_frame.grid_propagate(False)
        self._preview_label = tk.Label(
            prev_frame,
            text="Prévia do recorte",
            bg=t.bg_primary,
            fg=t.text_secondary,
        )
        self._preview_label.pack(fill="both", expand=True, padx=4, pady=4)

        self._validation_label = ctk.CTkLabel(
            right,
            text="Selecione uma região no jogo ou clique em Sugerir região.",
            font=(t.font_family, t.font_size_small),
            text_color=t.text_secondary,
            anchor="nw",
            wraplength=340,
            justify="left",
        )
        self._validation_label.grid(row=5, column=0, sticky="nsew", padx=t.pad_md, pady=t.pad_xs)

        nav = ctk.CTkFrame(right, fg_color="transparent")
        nav.grid(row=6, column=0, sticky="ew", padx=t.pad_md, pady=(t.pad_xs, t.pad_sm))
        nav.grid_columnconfigure((0, 1), weight=1)

        ActionButton(
            nav,
            tokens=t,
            text="Salvar referência",
            variant="secondary",
            command=lambda: self._save_current(advance=False),
        ).grid(row=0, column=0, sticky="ew", padx=(0, 2), pady=2)
        ActionButton(
            nav,
            tokens=t,
            text="Salvar e avançar",
            variant="primary",
            command=lambda: self._save_current(advance=True),
        ).grid(row=0, column=1, sticky="ew", padx=(2, 0), pady=2)

        ActionButton(
            nav,
            tokens=t,
            text="Testar reconhecimento",
            variant="secondary",
            command=self._on_test_recognition,
        ).grid(row=1, column=0, sticky="ew", padx=(0, 2), pady=2)
        self._btn_skip = ActionButton(
            nav,
            tokens=t,
            text="Pular por enquanto",
            variant="secondary",
            command=self._on_skip_step,
        )
        self._btn_skip.grid(row=1, column=1, sticky="ew", padx=(2, 0), pady=2)

        ActionButton(
            nav,
            tokens=t,
            text="← Anterior",
            variant="secondary",
            command=self._on_prev_step,
        ).grid(row=2, column=0, sticky="ew", padx=(0, 2), pady=2)
        ActionButton(
            nav,
            tokens=t,
            text="Próximo →",
            variant="secondary",
            command=self._on_next_step,
        ).grid(row=2, column=1, sticky="ew", padx=(2, 0), pady=2)

        ActionButton(
            nav,
            tokens=t,
            text="Voltar para Automação",
            variant="secondary",
            command=lambda: (
                self._on_return_to_automation() if callable(self._on_return_to_automation) else None
            ),
        ).grid(row=3, column=0, columnspan=2, sticky="ew", pady=(4, 0))

    @property
    def current_step(self) -> JourneyStep:
        return self._journey._steps[self._step_index]

    def sync_profiles(
        self,
        profiles: list[CalibrationProfile],
        active: CalibrationProfile | None,
        select_element: bool = True,
    ) -> None:
        self._profile_labels.clear()
        opts: list[str] = []
        active_lbl: str | None = None
        for p in profiles:
            if p.archived:
                continue
            lbl = f"{p.name} ({p.client_width}x{p.client_height})"
            self._profile_labels[lbl] = p
            opts.append(lbl)
            if active is not None and p.profile_id == active.profile_id:
                active_lbl = lbl
        if not opts:
            opts = ["Nenhum perfil"]
        self._profile_dropdown.configure(values=opts)
        if active_lbl is not None:
            self._profile_var.set(active_lbl)
        elif self._profile_var.get() not in self._profile_labels:
            self._profile_var.set(opts[0])
        if active is not None:
            self._step_index = self._journey.get_last_step_index(active.profile_id)
        self.refresh_step_view(select_element=select_element)

    def jump_to_element(self, element_id: str) -> None:
        idx = self._journey.find_step_index_for_element(element_id)
        if idx is not None:
            self._step_index = idx
            self._active_element_id = element_id
            if self._ctrl.active_profile is not None:
                self._journey.set_last_step_index(self._ctrl.active_profile.profile_id, idx)
        self.refresh_step_view()

    def sync_image(self, image_bgr: np.ndarray | None) -> None:
        self._canvas.set_image_bgr(image_bgr)
        roi = self._ctrl.current_roi
        self._canvas.set_roi(roi, notify=False)
        self._update_preview(roi)

    def _on_screen_element_chosen(self, label: str) -> None:
        eid = self._screen_elem_map.get(label)
        if eid:
            self._active_element_id = eid
            self.refresh_step_view(select_element=True)

    def refresh_step_view(self, select_element: bool = True) -> None:
        step = self.current_step
        self._step_var.set(step.title_pt)
        all_ids = self._journey.all_element_ids(step)
        if self._active_element_id not in all_ids:
            prof = self._ctrl.active_profile
            missing = self._journey.missing_elements_for_step(prof, step)
            self._active_element_id = missing[0] if missing else step.element_id

        if select_element and self._ctrl.selected_element_id != self._active_element_id:
            self._ctrl.select_element(self._active_element_id)

        prof = self._ctrl.active_profile
        self._screen_elem_map.clear()
        elem_opts: list[str] = []
        active_elem_lbl = ""
        missing_set = set(self._journey.missing_elements_for_step(prof, step))
        for eid in all_ids:
            ce = self._ctrl.service.catalog.get(eid)
            name = ce.display_name_pt if ce else eid
            mark = "• Pendente" if eid in missing_set else "✓ Salvo"
            lbl = f"{name} ({mark})"
            self._screen_elem_map[lbl] = eid
            elem_opts.append(lbl)
            if eid == self._active_element_id:
                active_elem_lbl = lbl
        self._screen_elem_dropdown.configure(values=elem_opts or [step.title_pt])
        if active_elem_lbl:
            self._screen_elem_var.set(active_elem_lbl)

        elem = self._ctrl.service.catalog.get(self._active_element_id)
        self._title_label.configure(text=step.title_pt)
        self._instruction_label.configure(text=step.instruction_pt)
        crop_tip = elem.crop_instruction_pt if elem and elem.crop_instruction_pt else ""
        self._hint_label.configure(text=f"Dica de recorte: {crop_tip}" if crop_tip else "")

        has_group = step.capture_group in self._captured_groups or any(
            g in self._captured_groups for g in step.reusable_from
        )
        st = self._journey.get_step_state(prof, step, has_captured_group=has_group)
        self._step_state_badge.configure(text=JOURNEY_STATE_LABELS_PT.get(st, st.value))
        self._btn_skip.configure(state="normal" if step.skippable else "disabled")
        self._btn_reuse.configure(state="normal" if has_group else "disabled")

        roi = self._ctrl.current_roi
        self._canvas.set_roi(roi, notify=False)
        self._update_preview(roi)
        self._update_readiness_summary()

    def _update_readiness_summary(self) -> None:
        prof = self._ctrl.active_profile
        rarity_id = (
            self._get_desired_rarity_id()
            if callable(self._get_desired_rarity_id)
            else "rarity.legendary"
        ) or "rarity.legendary"
        r = self._journey.assess_profile_readiness(prof, desired_rarity_id=rarity_id)
        steps = self._journey._steps
        done_cnt = sum(
            1
            for s in steps
            if self._journey.get_step_state(prof, s)
            in (JourneyStepState.SAVED, JourneyStepState.RECOGNIZED)
        )
        self._progress_bar.set(done_cnt / max(1, len(steps)))
        self._readiness_label.configure(
            text=(
                f"Progresso: {done_cnt}/{len(steps)} telas | "
                f"Auto: {'Pronto' if r.open_auto else 'Pendente'} | "
                f"Raridade: {'Pronto' if r.rarity else 'Pendente'} | "
                f"Martelos: {'Pronto' if r.hammers else 'Pendente'} | "
                f"Forja: {'Pronto' if r.forge else 'Pendente'} | "
                f"Equipamentos: {'Pronto' if r.observe_equipment else 'Pendente'}"
            )
        )

    def _on_profile_changed(self, label: str) -> None:
        prof = self._profile_labels.get(label)
        if prof is not None and callable(self._on_profile_select_requested):
            self._on_profile_select_requested(prof.profile_id)

    def _on_step_dropdown(self, label: str) -> None:
        idx = self._step_map.get(label)
        if idx is not None:
            self._step_index = idx
            if self._ctrl.active_profile is not None:
                self._journey.set_last_step_index(self._ctrl.active_profile.profile_id, idx)
            self.refresh_step_view()

    def _on_prev_step(self) -> None:
        if self._step_index > 0:
            self._step_index -= 1
            if self._ctrl.active_profile is not None:
                self._journey.set_last_step_index(
                    self._ctrl.active_profile.profile_id, self._step_index
                )
            self.refresh_step_view()

    def _on_next_step(self) -> None:
        if self._step_index < len(self._journey._steps) - 1:
            self._step_index += 1
            self._active_element_id = self._journey._steps[self._step_index].element_id
            if self._ctrl.active_profile is not None:
                self._journey.set_last_step_index(
                    self._ctrl.active_profile.profile_id, self._step_index
                )
            self.refresh_step_view()

    def _on_skip_step(self) -> None:
        prof = self._ctrl.active_profile
        step = self.current_step
        if not step.skippable:
            return
        if prof is not None:
            self._journey.mark_skipped(prof.profile_id, step.step_id, True)
        self._on_next_step()

    def _on_capture_now(self) -> None:
        if not callable(self._capture_live_with_reason):
            return
        win = self._get_connected_window() if callable(self._get_connected_window) else None
        if win is None:
            self._toast("Conecte-se ao jogo antes de capturar.", "warning")
            return
        img, reason, _backend = self._capture_live_with_reason()
        if img is None or is_frame_black(img):
            self._validation_label.configure(
                text=f"Captura inválida ou preta: {reason}. Deixe o jogo visível e tente novamente.",
                text_color=self._tokens.error,
            )
            self._toast("Captura inválida/preta rejeitada.", "error")
            return
        step = self.current_step
        src_label = f"Captura guiada ({step.title_pt})"
        self._captured_groups[step.capture_group] = (img.copy(), src_label)
        self._ctrl.load_live_capture(img, src_label)
        self._validation_label.configure(
            text="Captura válida realizada. Ajuste ou sugira a região e salve.",
            text_color=self._tokens.success,
        )

    def _on_start_countdown(self) -> None:
        if self._countdown_job is not None:
            self.after_cancel(self._countdown_job)
            self._countdown_job = None
            self._btn_countdown.configure(text="Contagem")
            self._validation_label.configure(
                text="Contagem cancelada.", text_color=self._tokens.text_secondary
            )
            return
        try:
            secs = int(self._countdown_var.get().rstrip("s"))
        except ValueError:
            secs = 3
        self._countdown_remaining = max(1, secs)
        self._tick_countdown()

    def _tick_countdown(self) -> None:
        if self._countdown_remaining <= 0:
            self._countdown_job = None
            self._btn_countdown.configure(text="Contagem")
            self._on_capture_now()
            return
        self._btn_countdown.configure(text=f"Cancelar ({self._countdown_remaining}s)")
        self._validation_label.configure(
            text=f"Prepare a tela do jogo... capturando em {self._countdown_remaining}s.",
            text_color=self._tokens.info,
        )
        self._countdown_remaining -= 1
        self._countdown_job = self.after(1000, self._tick_countdown)

    def _on_reuse_capture(self) -> None:
        step = self.current_step
        found = self._captured_groups.get(step.capture_group)
        if found is None:
            for grp in step.reusable_from:
                if grp in self._captured_groups:
                    found = self._captured_groups[grp]
                    break
        if found is None:
            self._toast("Nenhuma captura compatível disponível para reutilização.", "warning")
            return
        img, label = found
        self._ctrl.load_live_capture(img, f"Reutilizada: {label}")
        self._validation_label.configure(
            text="Captura anterior reutilizada com sucesso.",
            text_color=self._tokens.success,
        )

    def _on_suggest_roi(self) -> None:
        img = self._ctrl.active_image_bgr
        if img is None:
            self._toast("Capture ou reutilize uma imagem antes de sugerir.", "warning")
            return
        prof = self._ctrl.active_profile
        anchors: dict[str, tuple[int, int, int, int]] = {}
        if prof is not None:
            for eid, r in prof.elements.items():
                anchors[eid] = (r.x, r.y, r.width, r.height)
        sugs = self._suggester.suggest_for_step(img, self._active_element_id, anchor_boxes=anchors)
        if not sugs:
            self._validation_label.configure(
                text="Nenhuma região sugerida automaticamente. Desenhe o retângulo com o mouse.",
                text_color=self._tokens.warning,
            )
            return
        best = sugs[0]
        roi = (best.x, best.y, best.width, best.height)
        self._ctrl.set_current_roi(roi)
        self._canvas.set_roi(roi, notify=False)
        self._update_preview(roi)
        self._validation_label.configure(
            text=(
                f"Sugestão: {best.display_name_pt} ({best.width}x{best.height}).\n{best.notes_pt}"
            ),
            text_color=self._tokens.info,
        )

    def _on_canvas_roi_changed(self, roi: tuple[int, int, int, int] | None) -> None:
        self._ctrl.set_current_roi(roi)
        self._update_preview(roi)

    def _update_preview(self, roi: tuple[int, int, int, int] | None) -> None:
        img = self._ctrl.active_image_bgr
        if img is None or roi is None:
            self._preview_photo = None
            self._preview_label.configure(image="", text="Prévia do recorte")
            return
        x, y, w, h = roi
        ih, iw = img.shape[:2]
        if w <= 0 or h <= 0 or x < 0 or y < 0 or x + w > iw or y + h > ih:
            self._preview_photo = None
            self._preview_label.configure(image="", text="Região inválida")
            return
        crop = cv2.cvtColor(img[y : y + h, x : x + w], cv2.COLOR_BGR2RGB)
        pil = Image.fromarray(crop)
        pil.thumbnail((280, 110), Image.Resampling.LANCZOS)
        self._preview_photo = ImageTk.PhotoImage(pil)
        self._preview_label.configure(image=self._preview_photo, text="")

    def _save_current(self, advance: bool) -> None:
        if self._saving_in_flight:
            return
        prof = self._ctrl.active_profile
        if prof is None or self._ctrl.active_image_bgr is None or self._ctrl.current_roi is None:
            self._toast("Capture o jogo e selecione uma região antes de salvar.", "warning")
            return
        step = self.current_step
        eid = self._active_element_id
        if self._ctrl.selected_element_id != eid:
            self._ctrl.select_element(eid)
        if not self._ctrl.save_current_roi():
            self._validation_label.configure(
                text="Região inválida ou pendente. Ajuste a seleção antes de salvar.",
                text_color=self._tokens.error,
            )
            return

        self._saving_in_flight = True
        self._validation_label.configure(
            text="Salvando referência e validando persistência...",
            text_color=self._tokens.info,
        )

        def _after_save(ok: bool, msg: str) -> None:
            self._saving_in_flight = False
            if not ok:
                self._validation_label.configure(text=msg, text_color=self._tokens.error)
                return
            self._journey.mark_skipped(prof.profile_id, step.step_id, False)
            self._validation_label.configure(
                text="Referência salva com sucesso. Use 'Testar reconhecimento' para validar.",
                text_color=self._tokens.success,
            )
            if advance:
                cur_prof = self._ctrl.active_profile
                remaining = self._journey.missing_elements_for_step(cur_prof, step)
                if remaining:
                    self._active_element_id = remaining[0]
                    self.refresh_step_view(select_element=True)
                else:
                    self.refresh_step_view(select_element=False)
                    self._on_next_step()
            else:
                self.refresh_step_view(select_element=False)

        self._ctrl.save_new_reference_async(
            notes=f"Salvo via calibração rápida ({step.title_pt})",
            polarity=SamplePolarity.POSITIVE,
            on_completed=_after_save,
        )

    def _on_test_recognition(self) -> None:
        prof = self._ctrl.active_profile
        img = self._ctrl.active_image_bgr
        eid = self._active_element_id
        if prof is None or img is None:
            self._toast("Carregue um perfil e uma captura para testar.", "warning")
            return
        if self._recognition_service is None:
            self._toast("Serviço de reconhecimento indisponível.", "warning")
            return
        res = self._recognition_service.recognize_element(
            frame_bgr=img,
            profile=prof,
            element_id=eid,
        )
        if res.status == RecognitionStatus.DETECTED:
            self._journey.mark_recognized(prof.profile_id, eid, True)
            self._validation_label.configure(
                text=(
                    f"Referência reconhecida na captura atual (confiança {res.score:.2f}). "
                    "Valide também em outra captura independente quando possível."
                ),
                text_color=self._tokens.success,
            )
        else:
            self._validation_label.configure(
                text=(
                    f"Não encontrado ou ambíguo ({res.status.value}, melhor score {res.score:.2f}). "
                    "Ajuste a região ou faça uma nova captura."
                ),
                text_color=self._tokens.warning,
            )
        self.refresh_step_view(select_element=False)

    def _toast(self, msg: str, level: str) -> None:
        if callable(self._notify_toast):
            self._notify_toast(msg, level)
