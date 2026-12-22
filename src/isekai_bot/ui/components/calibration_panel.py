"""Responsive visual calibration laboratory panel with independent reference gallery."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from pathlib import Path
from tkinter import filedialog

import customtkinter as ctk
import cv2
import numpy as np
from PIL import Image, ImageTk

from isekai_bot.platform.windows.window_models import WindowInfo
from isekai_bot.ui.components.action_button import ActionButton
from isekai_bot.ui.components.calibration_canvas import CalibrationCanvas
from isekai_bot.ui.components.custom_dialogs import CustomConfirmDialog, CustomInputDialog
from isekai_bot.ui.components.guided_calibration_view import GuidedCalibrationView
from isekai_bot.ui.components.historical_capture_dialog import HistoricalCaptureDialog
from isekai_bot.ui.components.styled_dropdown import StyledDropdown
from isekai_bot.ui.controllers.calibration_controller import (
    CalibrationController,
    CalibrationUiCallbacks,
)
from isekai_bot.ui.theme.tokens import ThemeTokens
from isekai_bot.vision.calibration.guided_wizard import (
    GuidedCalibrationWizard,
    GuidedJourneyManager,
)
from isekai_bot.vision.calibration.models import (
    COMPATIBILITY_LABELS_PT_BR,
    POLARITY_LABELS_PT_BR,
    CalibrationProfile,
    CalibrationState,
    CompatibilityStatus,
    ElementReference,
    SamplePolarity,
)
from isekai_bot.vision.calibration.smart_suggester import SmartCalibrationSuggester
from isekai_bot.vision.calibration.validation import CompatibilityReport
from isekai_bot.vision.capture_storage import ManagedCaptureEntry
from isekai_bot.vision.recognition.recognition_service import RecognitionService

_PT_TO_POLARITY: dict[str, SamplePolarity] = {v: k for k, v in POLARITY_LABELS_PT_BR.items()}


class CalibrationPanel(ctk.CTkFrame):
    """Responsive interactive laboratory inside the 'Calibração visual' tab."""

    def __init__(
        self,
        master: ctk.CTkBaseClass,
        tokens: ThemeTokens,
        controller: CalibrationController,
        notify_toast: Callable[[str, str], None] | None = None,
        get_connected_window: Callable[[], WindowInfo | None] | None = None,
        on_capture_from_game: Callable[[], None] | None = None,
        list_managed_captures: Callable[[], list[ManagedCaptureEntry]] | None = None,
        resolve_capture_path: Callable[[ManagedCaptureEntry], Path] | None = None,
        get_desired_rarity_id: Callable[[], str | None] | None = None,
        get_equipment_policy: Callable[[], object] | None = None,
        on_return_to_automation: Callable[[], None] | None = None,
        is_automation_running: Callable[[], bool] | None = None,
        capture_live_with_reason: Callable[[], tuple[np.ndarray | None, str, str]] | None = None,
        recognition_service: RecognitionService | None = None,
        on_profile_changed_external: Callable[[CalibrationProfile | None], None] | None = None,
        journey_progress_file: Path | None = None,
        initial_profile_id: str | None = None,
    ) -> None:
        super().__init__(master, fg_color="transparent")
        self._tokens = tokens
        self._ctrl = controller
        self._notify_toast = notify_toast
        self._get_connected_window = get_connected_window
        self._on_capture_from_game = on_capture_from_game
        self._list_managed_captures = list_managed_captures
        self._resolve_capture_path = resolve_capture_path
        self._get_desired_rarity_id = get_desired_rarity_id
        self._get_equipment_policy = get_equipment_policy
        self._on_return_to_automation = on_return_to_automation
        self._is_automation_running = is_automation_running
        self._capture_live_with_reason = capture_live_with_reason
        self._recognition_service = recognition_service
        self._on_profile_changed_external = on_profile_changed_external
        self._initial_profile_id = initial_profile_id
        self._initial_profile_applied = False
        self._show_technical_ids = False
        self._calibration_mode = "guided"
        self._cached_profiles: list[CalibrationProfile] = []
        self._journey_manager = GuidedJourneyManager(
            progress_file=journey_progress_file,
            catalog=self._ctrl.service.catalog,
            templates_dir=self._ctrl.service._paths.calibration_templates_dir,
        )

        self._profile_map: dict[str, CalibrationProfile] = {}
        self._profile_var = ctk.StringVar(value="Nenhum perfil")
        self._profile_action_var = ctk.StringVar(value="Ações do perfil")
        self._show_archived_var = ctk.BooleanVar(value=False)

        self._catalog_collapsed = False
        self._context_var = ctk.StringVar(value="Todos")
        self._search_var = ctk.StringVar(value="")
        self._element_map: dict[str, str] = {}
        self._element_var = ctk.StringVar(value="Selecione um elemento")

        self._polarity_var = ctk.StringVar(value=POLARITY_LABELS_PT_BR[SamplePolarity.POSITIVE])
        self._notes_var = ctk.StringVar(value="")
        self._ref_map: dict[str, ElementReference] = {}
        self._ref_var = ctk.StringVar(value="Nenhuma amostra salva")

        self._roi_x_var = ctk.StringVar(value="0")
        self._roi_y_var = ctk.StringVar(value="0")
        self._roi_w_var = ctk.StringVar(value="0")
        self._roi_h_var = ctk.StringVar(value="0")
        self._updating_fields = False
        self._numeric_after_id: str | None = None

        self._crop_photo: ImageTk.PhotoImage | None = None
        self._ref_photo: ImageTk.PhotoImage | None = None
        self._last_profile_label = "Nenhum perfil"

        self._build_layout()
        self._bind_numeric_traces()
        self._ctrl.bind_callbacks(
            CalibrationUiCallbacks(
                on_profiles_loaded=self._on_profiles_loaded,
                on_active_profile_changed=self._on_active_profile_changed,
                on_image_loaded=self._on_image_loaded,
                on_references_updated=self._on_references_updated,
                on_state_changed=self._on_state_changed,
                on_message=self._on_message,
            )
        )
        self._refresh_element_list()
        self._ctrl.refresh_profiles_async(include_archived=False)

    def _build_layout(self) -> None:
        t = self._tokens
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)

        # Mode Switcher Bar (Modo guiado padrão | Laboratório avançado)
        mode_bar = ctk.CTkFrame(
            self,
            fg_color=t.bg_secondary,
            corner_radius=t.radius_sm,
            border_width=1,
            border_color=t.border,
        )
        mode_bar.grid(row=0, column=0, sticky="ew", pady=(0, t.pad_xs))

        self._btn_mode_guided = ActionButton(
            mode_bar,
            "Modo guiado",
            t,
            command=lambda: self.set_calibration_mode("guided"),
            variant="primary",
            width=125,
        )
        self._btn_mode_guided.pack(side="left", padx=(t.pad_xs, 2), pady=t.pad_xs)

        self._btn_mode_advanced = ActionButton(
            mode_bar,
            "Laboratório avançado",
            t,
            command=lambda: self.set_calibration_mode("advanced"),
            variant="secondary",
            width=155,
        )
        self._btn_mode_advanced.pack(side="left", padx=2, pady=t.pad_xs)

        self._guided_view = GuidedCalibrationView(
            self,
            tokens=t,
            controller=self._ctrl,
            journey_manager=self._journey_manager,
            notify_toast=self._notify_toast,
            get_connected_window=self._get_connected_window,
            capture_live_with_reason=self._capture_live_with_reason,
            on_profile_select_requested=self._select_profile_by_id,
            on_new_profile=self._on_new_profile,
            on_rename_profile=self._on_rename_profile,
            on_duplicate_profile=self._on_duplicate_profile,
            on_return_to_automation=self._on_return_to_automation,
            get_desired_rarity_id=self._get_desired_rarity_id,
            recognition_service=self._recognition_service,
        )
        self._guided_view.grid(row=1, column=0, sticky="nsew")

        self._advanced_frame = ctk.CTkFrame(self, fg_color="transparent")
        self._advanced_frame.grid(row=1, column=0, sticky="nsew")
        self._advanced_frame.grid_columnconfigure(1, weight=3)
        self._advanced_frame.grid_columnconfigure(2, weight=2)
        self._advanced_frame.grid_rowconfigure(1, weight=1)
        self._advanced_frame.grid_remove()

        # Compact Top Bar (never clips horizontally)
        top = ctk.CTkFrame(
            self._advanced_frame,
            fg_color=t.surface,
            corner_radius=t.radius_sm,
            border_width=1,
            border_color=t.border,
        )
        top.grid(row=0, column=0, columnspan=3, sticky="ew", pady=(0, t.pad_xs))

        self._btn_toggle_catalog = ActionButton(
            top, "◀ Catálogo", t, command=self._toggle_catalog, width=92
        )
        self._btn_toggle_catalog.pack(side="left", padx=(t.pad_xs, 4), pady=t.pad_xs)

        ctk.CTkLabel(top, text="Perfil:", font=(t.font_family, t.font_size_body, "bold")).pack(
            side="left", padx=(4, 4), pady=t.pad_xs
        )
        self._profile_menu = StyledDropdown(
            top,
            tokens=t,
            variable=self._profile_var,
            values=["Nenhum perfil"],
            command=self._on_profile_selected,
            width=185,
        )
        self._profile_menu.pack(side="left", padx=(0, 4), pady=t.pad_xs)

        ActionButton(
            top, "Novo", t, command=self._on_new_profile, variant="primary", width=64
        ).pack(side="left", padx=2, pady=t.pad_xs)

        self._profile_actions_menu = StyledDropdown(
            top,
            tokens=t,
            variable=self._profile_action_var,
            values=[
                "Renomear",
                "Duplicar",
                "Arquivar / Restaurar",
                "Excluir",
                "Exportar ZIP",
                "Importar ZIP",
            ],
            command=self._on_profile_action_selected,
            width=145,
        )
        self._profile_actions_menu.pack(side="left", padx=2, pady=t.pad_xs)

        ctk.CTkCheckBox(
            top,
            text="Arquivados",
            variable=self._show_archived_var,
            command=lambda: self._ctrl.refresh_profiles_async(self._show_archived_var.get()),
            font=(t.font_family, t.font_size_small),
            width=82,
        ).pack(side="left", padx=6)

        self._unsaved_badge = ctk.CTkLabel(
            top,
            text="",
            font=(t.font_family, t.font_size_small, "bold"),
            text_color=t.warning,
        )
        self._unsaved_badge.pack(side="right", padx=t.pad_xs)

        self._compat_label = ctk.CTkLabel(
            top,
            text="Compatibilidade: Desconhecido",
            font=(t.font_mono, t.font_size_small, "bold"),
            text_color=t.text_secondary,
        )
        self._compat_label.pack(side="right", padx=t.pad_sm)

        # Left Panel: Collapsible Semantic Catalog
        self._left_panel = ctk.CTkFrame(
            self._advanced_frame,
            fg_color=t.surface,
            corner_radius=t.radius_sm,
            border_width=1,
            border_color=t.border,
            width=225,
        )
        self._left_panel.grid(row=1, column=0, sticky="nsew", padx=(0, t.pad_xs))
        self._left_panel.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            self._left_panel,
            text="Catálogo semântico",
            font=(t.font_family, t.font_size_section, "bold"),
        ).grid(row=0, column=0, sticky="w", padx=t.pad_sm, pady=(t.pad_sm, t.pad_xs))

        StyledDropdown(
            self._left_panel,
            tokens=t,
            variable=self._context_var,
            values=["Todos", "Forja", "Raridades", "Equipamento", "Estados"],
            command=lambda _v: self._refresh_element_list(),
        ).grid(row=1, column=0, sticky="ew", padx=t.pad_sm, pady=2)

        search_entry = ctk.CTkEntry(
            self._left_panel,
            textvariable=self._search_var,
            placeholder_text="Pesquisar elemento...",
            fg_color=t.bg_secondary,
            border_color=t.border,
        )
        search_entry.grid(row=2, column=0, sticky="ew", padx=t.pad_sm, pady=2)
        search_entry.bind("<KeyRelease>", lambda _e: self._refresh_element_list())

        self._element_menu = StyledDropdown(
            self._left_panel,
            tokens=t,
            variable=self._element_var,
            values=["Selecione um elemento"],
            command=self._on_element_selected,
        )
        self._element_menu.grid(row=3, column=0, sticky="ew", padx=t.pad_sm, pady=t.pad_xs)

        self._elem_desc_label = ctk.CTkLabel(
            self._left_panel,
            text="Selecione um elemento do catálogo para calibrar.",
            font=(t.font_family, t.font_size_small),
            text_color=t.text_secondary,
            wraplength=200,
            justify="left",
            anchor="w",
        )
        self._elem_desc_label.grid(row=4, column=0, sticky="ew", padx=t.pad_sm, pady=t.pad_xs)

        ActionButton(
            self._left_panel,
            text="+ Novo elemento",
            tokens=t,
            command=self._on_add_custom_element,
            width=180,
        ).grid(row=5, column=0, sticky="ew", padx=t.pad_sm, pady=(t.pad_sm, t.pad_xs))

        ActionButton(
            self._left_panel,
            text="Assistente guiado",
            tokens=t,
            variant="primary",
            command=self._on_guided_wizard,
            width=180,
        ).grid(row=6, column=0, sticky="ew", padx=t.pad_sm, pady=(0, t.pad_xs))

        if self._on_return_to_automation is not None:
            ActionButton(
                self._left_panel,
                text="Voltar para Automação",
                tokens=t,
                command=self._on_return_to_automation,
                width=180,
            ).grid(row=7, column=0, sticky="ew", padx=t.pad_sm, pady=(0, t.pad_xs))

        ActionButton(
            self._left_panel,
            text="Sugerir regiões",
            tokens=t,
            command=self._on_suggest_regions,
            width=180,
        ).grid(row=8, column=0, sticky="ew", padx=t.pad_sm, pady=(0, t.pad_sm))

        # Center: Expandable Canvas + Compact Toolbars
        center = ctk.CTkFrame(self._advanced_frame, fg_color="transparent")
        center.grid(row=1, column=1, sticky="nsew", padx=t.pad_xs)
        center.grid_rowconfigure(2, weight=1)
        center.grid_columnconfigure(0, weight=1)

        src_bar = ctk.CTkFrame(
            center,
            fg_color=t.surface,
            corner_radius=t.radius_sm,
            border_width=1,
            border_color=t.border,
        )
        src_bar.grid(row=0, column=0, sticky="ew", pady=(0, 3))

        for lbl, cmd, var, w in [
            ("Capturar nova imagem", self._on_capture_new_image, "success", 145),
            ("Abrir histórico", self._on_open_historical, "secondary", 110),
            ("Importar imagem", self._on_import_image, "secondary", 115),
        ]:
            ActionButton(src_bar, lbl, t, command=cmd, variant=var, width=w).pack(
                side="left", padx=2, pady=t.pad_xs
            )

        ctools = ctk.CTkFrame(
            center,
            fg_color=t.surface,
            corner_radius=t.radius_sm,
            border_width=1,
            border_color=t.border,
        )
        ctools.grid(row=1, column=0, sticky="ew", pady=(0, t.pad_xs))

        self._btn_tool_select = ActionButton(
            ctools,
            "Selecionar ROI",
            t,
            command=lambda: self._canvas.set_tool_mode("select"),
            variant="primary",
            width=105,
        )
        self._btn_tool_select.pack(side="left", padx=2, pady=t.pad_xs)

        self._btn_tool_pan = ActionButton(
            ctools,
            "Mover imagem",
            t,
            command=lambda: self._canvas.set_tool_mode("pan"),
            variant="secondary",
            width=105,
        )
        self._btn_tool_pan.pack(side="left", padx=2, pady=t.pad_xs)

        for lbl, cmd, var, w in [
            ("-", lambda: self._canvas.zoom_out(), "secondary", 30),
            ("Ajustar", lambda: self._canvas.reset_view(), "secondary", 64),
            ("+", lambda: self._canvas.zoom_in(), "secondary", 30),
            ("Limpar", self._on_clear_roi_clicked, "danger", 62),
        ]:
            ActionButton(ctools, lbl, t, command=cmd, variant=var, width=w).pack(
                side="left", padx=2, pady=t.pad_xs
            )

        self._zoom_label = ctk.CTkLabel(ctools, text="100%", font=(t.font_mono, t.font_size_small))
        self._zoom_label.pack(side="right", padx=t.pad_sm)

        self._canvas = CalibrationCanvas(
            center,
            tokens=t,
            on_roi_changed=self._on_canvas_roi_changed,
            on_zoom_changed=lambda z: self._zoom_label.configure(text=f"{round(z * 100)}%"),
            on_tool_changed=self._on_tool_mode_changed,
        )
        self._canvas.grid(row=2, column=0, sticky="nsew")

        # Right Panel: Scrollable Inspector + Pinned Bottom Action Bar (NEVER cut off!)
        right_outer = ctk.CTkFrame(
            self._advanced_frame,
            fg_color=t.surface,
            corner_radius=t.radius_sm,
            border_width=1,
            border_color=t.border,
        )
        right_outer.grid(row=1, column=2, sticky="nsew", padx=(t.pad_xs, 0))
        right_outer.grid_columnconfigure(0, weight=1)
        right_outer.grid_rowconfigure(0, weight=1)

        self._inspector_scroll = ctk.CTkScrollableFrame(
            right_outer,
            fg_color="transparent",
        )
        self._inspector_scroll.grid(row=0, column=0, sticky="nsew", padx=2, pady=(2, 0))
        self._inspector_scroll.grid_columnconfigure(0, weight=1)

        sc = self._inspector_scroll
        ctk.CTkLabel(
            sc, text="Região de interesse", font=(t.font_family, t.font_size_section, "bold")
        ).grid(row=0, column=0, sticky="w", padx=t.pad_sm, pady=(t.pad_xs, 2))

        coord_grid = ctk.CTkFrame(sc, fg_color="transparent")
        coord_grid.grid(row=1, column=0, sticky="ew", padx=t.pad_sm)
        coord_grid.grid_columnconfigure((1, 3), weight=1)
        for idx, (lbl, var) in enumerate(
            [
                ("X:", self._roi_x_var),
                ("Y:", self._roi_y_var),
                ("L:", self._roi_w_var),
                ("A:", self._roi_h_var),
            ]
        ):
            r, c = divmod(idx, 2)
            ctk.CTkLabel(coord_grid, text=lbl, width=20).grid(row=r, column=c * 2, padx=2, pady=2)
            entry = ctk.CTkEntry(coord_grid, textvariable=var, width=68, fg_color=t.bg_secondary)
            entry.grid(row=r, column=c * 2 + 1, sticky="ew", padx=2, pady=2)
            entry.bind("<Return>", lambda _e: self._apply_numeric_roi_now())
            entry.bind("<FocusOut>", lambda _e: self._apply_numeric_roi_now())

        ActionButton(
            sc, "Aplicar coordenadas", t, command=self._apply_numeric_roi_now, width=140
        ).grid(row=2, column=0, sticky="ew", padx=t.pad_sm, pady=2)

        self._roi_feedback_label = ctk.CTkLabel(
            sc,
            text="Selecione uma região da imagem.",
            font=(t.font_family, t.font_size_small),
            text_color=t.text_secondary,
            wraplength=250,
            justify="left",
            anchor="w",
        )
        self._roi_feedback_label.grid(row=3, column=0, sticky="ew", padx=t.pad_sm)

        self._norm_label = ctk.CTkLabel(
            sc,
            text="Normalizada: -",
            font=(t.font_mono, t.font_size_small),
            text_color=t.text_secondary,
        )
        self._norm_label.grid(row=4, column=0, sticky="w", padx=t.pad_sm)

        ctk.CTkLabel(
            sc,
            text="Prévia da seleção atual",
            font=(t.font_family, t.font_size_small, "bold"),
            text_color=t.text_secondary,
        ).grid(row=5, column=0, sticky="w", padx=t.pad_sm, pady=(t.pad_xs, 0))

        preview_box = ctk.CTkFrame(
            sc,
            fg_color=t.bg_secondary,
            corner_radius=t.radius_sm,
            border_width=1,
            border_color=t.border,
            height=88,
        )
        preview_box.grid(row=6, column=0, sticky="ew", padx=t.pad_sm, pady=2)
        preview_box.grid_propagate(False)
        preview_box.grid_rowconfigure(0, weight=1)
        preview_box.grid_columnconfigure(0, weight=1)

        self._crop_preview_tk = tk.Label(
            preview_box,
            text="Prévia do recorte",
            bg=t.bg_secondary,
            fg=t.text_secondary,
            font=(t.font_family, t.font_size_small),
        )
        self._crop_preview_tk.grid(row=0, column=0, sticky="nsew", padx=4, pady=4)

        StyledDropdown(
            sc,
            tokens=t,
            variable=self._polarity_var,
            values=list(POLARITY_LABELS_PT_BR.values()),
        ).grid(row=7, column=0, sticky="ew", padx=t.pad_sm, pady=2)

        ctk.CTkEntry(
            sc,
            textvariable=self._notes_var,
            placeholder_text="Observações da amostra...",
            fg_color=t.bg_secondary,
        ).grid(row=8, column=0, sticky="ew", padx=t.pad_sm, pady=2)

        # Reference Gallery section
        ctk.CTkLabel(
            sc,
            text="Galeria de referências salvas",
            font=(t.font_family, t.font_size_section, "bold"),
        ).grid(row=9, column=0, sticky="w", padx=t.pad_sm, pady=(t.pad_sm, 2))

        self._ref_menu = StyledDropdown(
            sc,
            tokens=t,
            variable=self._ref_var,
            values=["Nenhuma amostra salva"],
            command=self._on_reference_selected,
        )
        self._ref_menu.grid(row=10, column=0, sticky="ew", padx=t.pad_sm, pady=2)

        ref_preview_box = ctk.CTkFrame(
            sc,
            fg_color=t.bg_secondary,
            corner_radius=t.radius_sm,
            border_width=1,
            border_color=t.border,
            height=74,
        )
        ref_preview_box.grid(row=11, column=0, sticky="ew", padx=t.pad_sm, pady=2)
        ref_preview_box.grid_propagate(False)
        ref_preview_box.grid_rowconfigure(0, weight=1)
        ref_preview_box.grid_columnconfigure(0, weight=1)

        self._ref_thumb_tk = tk.Label(
            ref_preview_box,
            text="PNG da referência",
            bg=t.bg_secondary,
            fg=t.text_secondary,
            font=(t.font_family, t.font_size_small),
        )
        self._ref_thumb_tk.grid(row=0, column=0, sticky="nsew", padx=4, pady=4)

        self._ref_meta_label = ctk.CTkLabel(
            sc,
            text="Selecione uma referência salva.",
            font=(t.font_family, t.font_size_small),
            text_color=t.text_secondary,
            wraplength=250,
            justify="left",
            anchor="w",
        )
        self._ref_meta_label.grid(row=12, column=0, sticky="ew", padx=t.pad_sm, pady=2)

        ref_btns = ctk.CTkFrame(sc, fg_color="transparent")
        ref_btns.grid(row=13, column=0, sticky="ew", padx=t.pad_sm, pady=(2, t.pad_xs))
        ref_btns.grid_columnconfigure((0, 1, 2, 3), weight=1)

        ActionButton(ref_btns, "Restaurar", t, command=self._on_restore_ref_roi, width=64).grid(
            row=0, column=0, sticky="ew", padx=1
        )
        ActionButton(ref_btns, "Obs.", t, command=self._on_edit_ref_notes, width=48).grid(
            row=0, column=1, sticky="ew", padx=1
        )
        ActionButton(ref_btns, "Ativar", t, command=self._on_toggle_ref, width=54).grid(
            row=0, column=2, sticky="ew", padx=1
        )
        ActionButton(
            ref_btns, "Excluir", t, command=self._on_delete_ref, variant="danger", width=56
        ).grid(row=0, column=3, sticky="ew", padx=1)

        # Pinned Bottom Action Bar (ALWAYS visible!)
        self._pinned_actions = ctk.CTkFrame(
            right_outer,
            fg_color=t.bg_secondary,
            corner_radius=0,
            border_width=1,
            border_color=t.border,
        )
        self._pinned_actions.grid(row=1, column=0, sticky="ew")
        self._pinned_actions.grid_columnconfigure((0, 1), weight=1)

        self._btn_save_roi = ActionButton(
            self._pinned_actions,
            "Salvar ROI",
            t,
            command=self._ctrl.save_current_roi,
            variant="secondary",
            width=110,
        )
        self._btn_save_roi.grid(row=0, column=0, sticky="ew", padx=(t.pad_sm, 2), pady=t.pad_xs)

        self._btn_update_ref = ActionButton(
            self._pinned_actions,
            "Atualizar amostra",
            t,
            command=self._on_update_selected_ref,
            variant="secondary",
            width=115,
        )
        self._btn_update_ref.grid(row=0, column=1, sticky="ew", padx=(2, t.pad_sm), pady=t.pad_xs)

        self._btn_save_sample = ActionButton(
            self._pinned_actions,
            "Salvar nova amostra",
            t,
            command=self._on_save_new_sample_clicked,
            variant="success",
            width=220,
        )
        self._btn_save_sample.grid(
            row=1, column=0, columnspan=2, sticky="ew", padx=t.pad_sm, pady=(0, t.pad_xs)
        )

        # Bottom status bar
        self._bottom_label = ctk.CTkLabel(
            self._advanced_frame,
            text="Estado: Sem perfil | Imagem: Nenhuma | Calibração: 0 referências",
            font=(t.font_family, t.font_size_small),
            text_color=t.text_secondary,
            anchor="w",
        )
        self._bottom_label.grid(row=2, column=0, columnspan=3, sticky="ew", pady=(t.pad_xs, 0))

    def set_calibration_mode(self, mode: str) -> None:
        self._calibration_mode = "advanced" if mode == "advanced" else "guided"
        if self._calibration_mode == "guided":
            self._advanced_frame.grid_remove()
            self._guided_view.grid()
            self._btn_mode_guided.configure(variant="primary")
            self._btn_mode_advanced.configure(variant="secondary")
            self._guided_view.sync_profiles(
                self._cached_profiles,
                self._ctrl.active_profile,
                select_element=(self._calibration_mode == "guided"),
            )
            self._guided_view.sync_image(self._ctrl.active_image_bgr)
        else:
            self._guided_view.grid_remove()
            self._advanced_frame.grid()
            self._btn_mode_guided.configure(variant="secondary")
            self._btn_mode_advanced.configure(variant="primary")

    def open_guided_step_for_element(self, element_id: str) -> None:
        self.set_calibration_mode("guided")
        self._guided_view.jump_to_element(element_id)

    def _select_profile_by_id(self, profile_id: str) -> None:
        if callable(self._is_automation_running) and self._is_automation_running():
            self._toast("Não é possível trocar de perfil com a automação em execução.", "warning")
            return
        for lbl, p in self._profile_map.items():
            if p.profile_id == profile_id:
                self._profile_var.set(lbl)
                self._on_profile_selected(lbl)
                return

    def _toggle_catalog(self) -> None:
        self._catalog_collapsed = not self._catalog_collapsed
        if self._catalog_collapsed:
            self._left_panel.grid_remove()
            self._btn_toggle_catalog.configure(text="▶ Catálogo")
        else:
            self._left_panel.grid()
            self._btn_toggle_catalog.configure(text="◀ Catálogo")

    def _bind_numeric_traces(self) -> None:
        for var in (self._roi_x_var, self._roi_y_var, self._roi_w_var, self._roi_h_var):
            var.trace_add("write", self._on_numeric_var_write)

    def _on_numeric_var_write(self, *_args: object) -> None:
        if self._updating_fields:
            return
        self._ctrl.set_pending_numeric_edit(True)
        self._sync_action_states()
        if self._numeric_after_id is not None:
            self.after_cancel(self._numeric_after_id)
        self._numeric_after_id = self.after(180, self._apply_numeric_roi_now)

    def _apply_numeric_roi_now(self) -> None:
        self._numeric_after_id = None
        if self._updating_fields or self._ctrl.active_image_bgr is None:
            return
        raw_vals = [
            self._roi_x_var.get().strip(),
            self._roi_y_var.get().strip(),
            self._roi_w_var.get().strip(),
            self._roi_h_var.get().strip(),
        ]
        if any(v == "" or v == "-" for v in raw_vals):
            self._ctrl.set_pending_numeric_edit(True)
            self._roi_feedback_label.configure(
                text="Preencha todos os campos X, Y, L, A.", text_color=self._tokens.warning
            )
            self._sync_action_states()
            return
        try:
            x, y, w, h = (int(v) for v in raw_vals)
        except ValueError:
            self._ctrl.set_pending_numeric_edit(True)
            self._roi_feedback_label.configure(
                text="Coordenadas inválidas: informe apenas inteiros.",
                text_color=self._tokens.error,
            )
            self._sync_action_states()
            return

        ok, msg = self._ctrl.set_current_roi((x, y, w, h))
        if not ok:
            self._roi_feedback_label.configure(text=msg, text_color=self._tokens.error)
            self._clear_crop_preview("ROI inválida")
            self._sync_action_states()
            return

        self._canvas.set_roi((x, y, w, h), notify=False)
        self._refresh_crop_preview((x, y, w, h))
        self._roi_feedback_label.configure(
            text="Prévia atualizada.", text_color=self._tokens.success
        )
        self._sync_action_states()

    def _on_tool_mode_changed(self, mode: str) -> None:
        if mode == "pan":
            self._btn_tool_pan.configure(
                fg_color=self._tokens.accent, hover_color=self._tokens.accent_hover
            )
            self._btn_tool_select.configure(
                fg_color=self._tokens.surface_elevated, hover_color=self._tokens.border
            )
        else:
            self._btn_tool_select.configure(
                fg_color=self._tokens.accent, hover_color=self._tokens.accent_hover
            )
            self._btn_tool_pan.configure(
                fg_color=self._tokens.surface_elevated, hover_color=self._tokens.border
            )

    def _on_clear_roi_clicked(self) -> None:
        self._canvas.set_roi(None, notify=True)

    def _confirm_unsaved_or_save(self) -> bool:
        if not self._ctrl.unsaved_changes:
            return True
        ans = CustomConfirmDialog.ask_save_discard_cancel(
            self,
            self._tokens,
            "Alterações não salvas",
            "Existem alterações de ROI não salvas. Deseja salvar a ROI operacional antes de continuar?",
        )
        if ans is None:
            return False
        if ans is True:
            return self._ctrl.save_current_roi()
        return True

    def _on_profile_action_selected(self, action: str) -> None:
        self._profile_action_var.set("Ações do perfil")
        handlers = {
            "Renomear": self._on_rename_profile,
            "Duplicar": self._on_duplicate_profile,
            "Arquivar / Restaurar": self._on_archive_toggle,
            "Excluir": self._on_delete_profile,
            "Exportar ZIP": self._on_export_profile,
            "Importar ZIP": self._on_import_profile,
        }
        fn = handlers.get(action)
        if fn:
            fn()

    def _on_new_profile(self) -> None:
        if not self._confirm_unsaved_or_save():
            return
        name = CustomInputDialog.ask(
            self, self._tokens, "Novo perfil", "Nome do perfil de calibração:"
        )
        if not name or not name.strip():
            return
        win = self._get_connected_window() if callable(self._get_connected_window) else None
        self._ctrl.create_profile(name=name.strip(), description="", window=win)

    def _on_rename_profile(self) -> None:
        if self._ctrl.active_profile is None:
            return
        name = CustomInputDialog.ask(
            self,
            self._tokens,
            "Renomear perfil",
            "Novo nome do perfil:",
            initial_value=self._ctrl.active_profile.name,
        )
        if not name or not name.strip():
            return
        win = self._get_connected_window() if callable(self._get_connected_window) else None
        self._ctrl.rename_active_profile(name.strip(), win)

    def _on_duplicate_profile(self) -> None:
        if self._ctrl.active_profile is None or not self._confirm_unsaved_or_save():
            return
        name = CustomInputDialog.ask(
            self,
            self._tokens,
            "Duplicar perfil",
            "Nome do novo perfil:",
            initial_value=f"{self._ctrl.active_profile.name} (Cópia)",
        )
        if not name or not name.strip():
            return
        win = self._get_connected_window() if callable(self._get_connected_window) else None
        self._ctrl.duplicate_active_profile(name.strip(), win)

    def _on_archive_toggle(self) -> None:
        prof = self._ctrl.active_profile
        if prof is None or not self._confirm_unsaved_or_save():
            return
        win = self._get_connected_window() if callable(self._get_connected_window) else None
        self._ctrl.set_active_profile_archived(not prof.archived, win)

    def _on_delete_profile(self) -> None:
        prof = self._ctrl.active_profile
        if prof is None:
            return
        ref_count = len(prof.references)
        roi_count = len(prof.elements)
        if CustomConfirmDialog.ask_confirm(
            self,
            self._tokens,
            "Excluir perfil",
            f"Excluir permanentemente o perfil '{prof.name}'?\n"
            f"Referências afetadas: {roi_count} ROI(s) e {ref_count} amostra(s).\n"
            "Capturas externas serão preservadas.",
            destructive=True,
            confirm_label="Excluir",
        ):
            self._ctrl.delete_active_profile()

    def _on_export_profile(self) -> None:
        if self._ctrl.active_profile is None:
            return
        dest = filedialog.asksaveasfilename(
            title="Exportar perfil de calibração",
            defaultextension=".zip",
            initialfile=f"{self._ctrl.active_profile.name}.zip",
            filetypes=[("Pacote ZIP", "*.zip")],
        )
        if not dest:
            return
        try:
            out = self._ctrl.service.export_profile_package(
                self._ctrl.active_profile.profile_id, Path(dest)
            )
            self._toast(f"Perfil exportado: {out.name}", "success")
        except Exception as exc:
            self._toast(f"Erro ao exportar perfil: {exc}", "error")

    def _on_import_profile(self) -> None:
        if not self._confirm_unsaved_or_save():
            return
        src = filedialog.askopenfilename(
            title="Importar pacote de perfil (.zip)",
            filetypes=[("Pacote ZIP", "*.zip")],
        )
        if not src:
            return
        try:
            prof = self._ctrl.service.import_profile_package(Path(src))
            win = self._get_connected_window() if callable(self._get_connected_window) else None
            self._ctrl.set_active_profile(prof, win)
            self._ctrl.refresh_profiles_async()
            self._toast(f"Perfil '{prof.name}' importado com sucesso.", "success")
        except Exception as exc:
            self._toast(f"Falha ao importar perfil: {exc}", "error")

    def _on_profile_selected(self, label: str) -> None:
        if callable(self._is_automation_running) and self._is_automation_running():
            self._profile_var.set(self._last_profile_label)
            self._toast("Não é possível trocar de perfil com a automação em execução.", "warning")
            return
        prof = self._profile_map.get(label)
        if prof is None:
            return
        if not self._confirm_unsaved_or_save():
            self._profile_var.set(self._last_profile_label)
            return
        self._last_profile_label = label
        win = self._get_connected_window() if callable(self._get_connected_window) else None
        self._ctrl.set_active_profile(prof, win)

    def _refresh_element_list(self) -> None:
        prev_eid = self._ctrl.selected_element_id or self._element_map.get(self._element_var.get())
        elems = self._ctrl.service.catalog.filter_elements(
            query=self._search_var.get(),
            context=self._context_var.get(),
        )
        self._element_map.clear()
        opts: list[str] = []
        prof = self._ctrl.active_profile
        for e in elems:
            cnt = (
                sum(1 for r in prof.references.values() if r.element_id == e.element_id)
                if prof
                else 0
            )
            badge = (
                f" [{cnt} ref]"
                if cnt > 0
                else (" [ROI]" if (prof and e.element_id in prof.elements) else "")
            )
            lbl = (
                f"{e.element_id} — {e.display_name_pt}{badge}"
                if self._show_technical_ids
                else f"{e.display_name_pt}{badge}"
            )
            self._element_map[lbl] = e.element_id
            opts.append(lbl)
        if not opts:
            opts = ["Nenhum elemento encontrado"]
        self._element_menu.configure(values=opts)
        matched_lbl = (
            next((lbl for lbl, eid in self._element_map.items() if eid == prev_eid), None)
            if prev_eid
            else None
        )
        if matched_lbl is not None:
            self._element_var.set(matched_lbl)
        elif self._element_var.get() not in self._element_map:
            self._element_var.set(opts[0])
            self._on_element_selected(opts[0])

    def _on_element_selected(self, label: str) -> None:
        eid = self._element_map.get(label)
        if eid != self._ctrl.selected_element_id and not self._confirm_unsaved_or_save():
            return
        self._ctrl.select_element(eid)
        elem = self._ctrl.service.catalog.get(eid) if eid else None
        self._elem_desc_label.configure(
            text=elem.description_pt if elem else "Selecione um elemento do catálogo."
        )
        roi = self._ctrl.current_roi
        self._canvas.set_roi(roi, notify=False)
        self._sync_fields_and_preview(roi)

    def _on_add_custom_element(self) -> None:
        eid = CustomInputDialog.ask(
            self, self._tokens, "Novo elemento", "Identificador (ex.: rarity.celestial):"
        )
        if not eid:
            return
        name = CustomInputDialog.ask(self, self._tokens, "Nome de exibição", "Nome em PT-BR:")
        if not name:
            return
        self._ctrl.add_custom_element(eid, "Raridades", name)
        self._refresh_element_list()

    def _on_guided_wizard(self) -> None:
        if not self._confirm_unsaved_or_save():
            return
        prof = self._ctrl.active_profile
        if prof is None:
            if callable(self._notify_toast):
                self._notify_toast(
                    "Selecione ou crie um perfil antes de usar o assistente.", "warning"
                )
            return
        templates_dir = getattr(
            getattr(self._ctrl.service, "_paths", None), "calibration_templates_dir", None
        )
        if templates_dir is None:
            templates_dir = getattr(
                getattr(self._ctrl.service, "_templates", None), "base_dir", None
            )
        desired_rarity_id: str | None = None
        if callable(self._get_desired_rarity_id):
            desired_rarity_id = self._get_desired_rarity_id()
            if desired_rarity_id is None:
                desired_rarity_id = ""
        else:
            selected_eid = self._element_map.get(self._element_var.get())
            desired_rarity_id = (
                selected_eid if selected_eid and selected_eid.startswith("rarity.") else None
            )
        eq_policy = None
        if callable(self._get_equipment_policy):
            pol_val = self._get_equipment_policy()
            eq_policy = str(getattr(pol_val, "value", pol_val))
        wizard = GuidedCalibrationWizard(self._ctrl.service.catalog, templates_dir=templates_dir)
        step = wizard.next_step(
            prof, desired_rarity_id=desired_rarity_id, equipment_policy=eq_policy
        )
        if step is None:
            if callable(self._notify_toast):
                self._notify_toast(
                    "Todos os elementos essenciais deste perfil já possuem referência válida.",
                    "success",
                )
            return
        self._context_var.set("Todos")
        self._search_var.set("")
        self._refresh_element_list()
        target_lbl = next(
            (lbl for lbl, eid in self._element_map.items() if eid == step.element_id),
            None,
        )
        if target_lbl is not None:
            self._element_var.set(target_lbl)
            self._on_element_selected(target_lbl)
        self._elem_desc_label.configure(
            text=(
                f"[{step.feature_name}] {step.display_name_pt} "
                f"({step.remaining_count}/{step.total_count} pendente)\n"
                f"{step.instruction_pt}\nMotivo: {step.reason_pt}"
            )
        )
        if callable(self._notify_toast):
            self._notify_toast(
                f"Próximo passo ({step.feature_name}): {step.display_name_pt}", "info"
            )

    def _on_suggest_regions(self) -> None:
        img = self._ctrl.active_image_bgr
        if img is None:
            if callable(self._notify_toast):
                self._notify_toast("Carregue uma captura antes de sugerir regiões.", "warning")
            return
        suggester = SmartCalibrationSuggester()
        all_sugs = []
        for ctx_name in (
            "Menu Auto",
            "Lista de raridades",
            "Lista de martelos",
            "Comparação de equipamentos",
        ):
            all_sugs.extend(suggester.suggest_for_context(img, ctx_name))
        if not all_sugs:
            if callable(self._notify_toast):
                self._notify_toast("Nenhuma região candidata sugerida nesta captura.", "info")
            return
        first = all_sugs[0]
        self._context_var.set("Todos")
        self._search_var.set("")
        self._refresh_element_list()
        target_lbl = next(
            (lbl for lbl, eid in self._element_map.items() if eid == first.element_id),
            None,
        )
        if target_lbl is not None:
            self._element_var.set(target_lbl)
            self._on_element_selected(target_lbl)
        from isekai_bot.vision.calibration.models import RegionOfInterest

        roi = RegionOfInterest(
            roi_id=f"sug_{first.element_id}",
            element_id=first.element_id,
            profile_id=self._ctrl.active_profile.profile_id if self._ctrl.active_profile else "",
            x=first.x,
            y=first.y,
            width=first.width,
            height=first.height,
            normalized_x=first.x / max(1, img.shape[1]),
            normalized_y=first.y / max(1, img.shape[0]),
            normalized_width=first.width / max(1, img.shape[1]),
            normalized_height=first.height / max(1, img.shape[0]),
            reference_width=img.shape[1],
            reference_height=img.shape[0],
        )
        self._canvas.set_roi(roi, notify=True)
        self._sync_fields_and_preview(roi)
        summary = "\n".join(
            f"• {s.display_name_pt} ({s.context_name}): {s.x},{s.y} {s.width}x{s.height}"
            for s in all_sugs[:8]
        )
        self._elem_desc_label.configure(
            text=f"Sugestões detectadas (revise e salve manualmente):\n{summary}"
        )
        if callable(self._notify_toast):
            self._notify_toast(
                f"{len(all_sugs)} região(ões) sugerida(s); revise antes de salvar.", "info"
            )

    def _on_capture_new_image(self) -> None:
        if not self._confirm_unsaved_or_save():
            return
        if callable(self._on_capture_from_game):
            self._on_capture_from_game()

    def _on_open_historical(self) -> None:
        if not self._confirm_unsaved_or_save():
            return
        if not callable(self._list_managed_captures) or not callable(self._resolve_capture_path):
            return
        HistoricalCaptureDialog(
            self,
            tokens=self._tokens,
            list_captures=self._list_managed_captures,
            resolve_path=self._resolve_capture_path,
            on_selected=self._ctrl.load_historical_capture_async,
        )

    def _on_import_image(self) -> None:
        if not self._confirm_unsaved_or_save():
            return
        path = filedialog.askopenfilename(
            title="Importar imagem de referência",
            filetypes=[("Imagens", "*.png;*.jpg;*.jpeg;*.bmp;*.webp")],
        )
        if path:
            self._ctrl.import_external_image_async(Path(path))

    def _on_canvas_roi_changed(self, roi: tuple[int, int, int, int] | None) -> None:
        ok, msg = self._ctrl.set_current_roi(roi)
        self._sync_fields_and_preview(roi if ok else None)
        self._roi_feedback_label.configure(
            text=msg,
            text_color=self._tokens.success if (roi and ok) else self._tokens.text_secondary,
        )

    def _sync_fields_and_preview(self, roi: tuple[int, int, int, int] | None) -> None:
        self._updating_fields = True
        try:
            if roi is None:
                self._roi_x_var.set("0")
                self._roi_y_var.set("0")
                self._roi_w_var.set("0")
                self._roi_h_var.set("0")
                self._norm_label.configure(text="Normalizada: -")
                self._clear_crop_preview("Prévia do recorte")
            else:
                x, y, w, h = roi
                self._roi_x_var.set(str(x))
                self._roi_y_var.set(str(y))
                self._roi_w_var.set(str(w))
                self._roi_h_var.set(str(h))
                self._refresh_crop_preview(roi)
        finally:
            self._updating_fields = False
        self._sync_action_states()

    def _clear_crop_preview(self, message: str) -> None:
        self._crop_photo = None
        self._crop_preview_tk.configure(image="", text=message)

    def _refresh_crop_preview(self, roi: tuple[int, int, int, int]) -> None:
        img = self._ctrl.active_image_bgr
        if img is None:
            self._clear_crop_preview("Nenhuma imagem carregada")
            return
        x, y, w, h = roi
        ih, iw = img.shape[:2]
        self._norm_label.configure(
            text=f"Norm: ({x / iw:.3f}, {y / ih:.3f}, {w / iw:.3f}, {h / ih:.3f}) | {w}x{h}px"
        )
        crop = self._ctrl.get_preview_crop_bgr()
        if crop is None:
            self._clear_crop_preview("Prévia indisponível")
            return
        rgb = cv2.cvtColor(crop, cv2.COLOR_BGR2RGB)
        pil_crop = Image.fromarray(rgb, mode="RGB")
        scale = min(220 / max(1, w), 78 / max(1, h), 1.0)
        disp_w = max(1, int(round(w * scale)))
        disp_h = max(1, int(round(h * scale)))
        resized = pil_crop.resize((disp_w, disp_h), Image.Resampling.NEAREST)
        self._crop_photo = ImageTk.PhotoImage(resized)
        self._crop_preview_tk.configure(image=self._crop_photo, text="")

    def _on_save_new_sample_clicked(self) -> None:
        polarity = _PT_TO_POLARITY.get(self._polarity_var.get(), SamplePolarity.POSITIVE)
        self._ctrl.save_new_reference_async(self._notes_var.get(), polarity)

    def _on_update_selected_ref(self) -> None:
        ref = self._ref_map.get(self._ref_var.get())
        if ref is None:
            self._toast("Selecione uma amostra na galeria para atualizar.", "warning")
            return
        if not CustomConfirmDialog.ask_confirm(
            self,
            self._tokens,
            "Atualizar amostra existente",
            f"Substituir as coordenadas e o PNG de '{ref.friendly_name}' pela seleção atual?",
            destructive=False,
            confirm_label="Atualizar",
        ):
            return
        polarity = _PT_TO_POLARITY.get(self._polarity_var.get(), SamplePolarity.POSITIVE)
        self._ctrl.update_reference(
            ref.reference_id, notes=self._notes_var.get(), polarity=polarity, use_current_roi=True
        )

    def _on_reference_selected(self, label: str) -> None:
        ref = self._ref_map.get(label)
        if ref is None:
            self._ref_photo = None
            self._ref_thumb_tk.configure(image="", text="PNG da referência")
            self._ref_meta_label.configure(text="Selecione uma referência salva.")
            return

        pol_pt = POLARITY_LABELS_PT_BR.get(ref.polarity, ref.polarity.value)
        rev_tag = " | REQUER REVISÃO" if ref.needs_review else ""
        state_tag = "Ativa" if ref.enabled else "Desativada"
        self._ref_meta_label.configure(
            text=(
                f"{ref.friendly_name} ({state_tag}{rev_tag})\n"
                f"ROI: ({ref.x}, {ref.y}, {ref.width}x{ref.height}) em {ref.reference_width}x{ref.reference_height}\n"
                f"Polaridade: {pol_pt} | Origem: {ref.source_label or ref.source_kind}"
            )
        )
        png_path = self._ctrl.service.templates_repo.templates_dir / ref.template_rel_path
        if png_path.exists():
            try:
                with Image.open(png_path) as img:
                    rgb = img.convert("RGB")
                    rgb.thumbnail((220, 66), Image.Resampling.NEAREST)
                    self._ref_photo = ImageTk.PhotoImage(rgb)
                    self._ref_thumb_tk.configure(image=self._ref_photo, text="")
            except Exception:
                self._ref_photo = None
                self._ref_thumb_tk.configure(image="", text="Erro ao ler PNG")
        else:
            self._ref_photo = None
            self._ref_thumb_tk.configure(image="", text="PNG ausente")

    def _on_restore_ref_roi(self) -> None:
        ref = self._ref_map.get(self._ref_var.get())
        if ref is None:
            return
        if ref.needs_review:
            self._toast("Esta amostra legada requer recalibração manual.", "warning")
            return
        self._canvas.set_roi((ref.x, ref.y, ref.width, ref.height), notify=True)

    def _on_edit_ref_notes(self) -> None:
        ref = self._ref_map.get(self._ref_var.get())
        if ref is None:
            return
        notes = CustomInputDialog.ask(
            self,
            self._tokens,
            "Observações da amostra",
            f"Observações para '{ref.friendly_name}':",
            initial_value=ref.notes,
        )
        if notes is not None:
            self._ctrl.update_reference(ref.reference_id, notes=notes)

    def _on_toggle_ref(self) -> None:
        ref = self._ref_map.get(self._ref_var.get())
        if ref is None:
            return
        self._ctrl.toggle_reference_enabled(ref.reference_id)

    def _on_delete_ref(self) -> None:
        ref = self._ref_map.get(self._ref_var.get())
        if ref is None:
            return
        if CustomConfirmDialog.ask_confirm(
            self,
            self._tokens,
            "Excluir amostra",
            f"Excluir permanentemente '{ref.friendly_name}' e seu PNG?",
            destructive=True,
            confirm_label="Excluir",
        ):
            self._ctrl.delete_reference(ref.reference_id)

    def _on_profiles_loaded(self, profiles: list[CalibrationProfile]) -> None:
        self._cached_profiles = list(profiles)
        self._profile_map.clear()
        opts: list[str] = []
        for p in profiles:
            arch = " [ARQ]" if p.archived else ""
            lbl = f"{p.name} ({p.client_width}x{p.client_height}){arch}"
            self._profile_map[lbl] = p
            opts.append(lbl)
        if not opts:
            opts = ["Nenhum perfil"]
        self._profile_menu.configure(values=opts)
        self._guided_view.sync_profiles(
            self._cached_profiles,
            self._ctrl.active_profile,
            select_element=(self._calibration_mode == "guided"),
        )
        if not self._initial_profile_applied and self._ctrl.active_profile is None:
            self._initial_profile_applied = True
            active_list = [p for p in profiles if not p.archived]
            target: CalibrationProfile | None = None
            if self._initial_profile_id:
                target = next(
                    (p for p in active_list if p.profile_id == self._initial_profile_id), None
                )
            if target is None and len(active_list) == 1:
                target = active_list[0]
            if target is not None:
                win = self._get_connected_window() if callable(self._get_connected_window) else None
                self._ctrl.set_active_profile(target, win)

    def _on_active_profile_changed(
        self,
        profile: CalibrationProfile | None,
        report: CompatibilityReport | None,
    ) -> None:
        if callable(self._on_profile_changed_external):
            self._on_profile_changed_external(profile)
        self._guided_view.sync_profiles(
            self._cached_profiles,
            profile,
            select_element=(self._calibration_mode == "guided"),
        )
        if profile is None:
            self._compat_label.configure(
                text="Compatibilidade: Desconhecido", text_color=self._tokens.text_secondary
            )
            self._canvas.set_saved_rois([])
            self._sync_fields_and_preview(None)
            return

        color_map = {
            CompatibilityStatus.COMPATIBLE: self._tokens.success,
            CompatibilityStatus.REVIEW_REQUIRED: self._tokens.warning,
            CompatibilityStatus.INCOMPATIBLE: self._tokens.error,
            CompatibilityStatus.UNKNOWN: self._tokens.text_secondary,
        }
        status = report.status if report else CompatibilityStatus.UNKNOWN
        status_pt = COMPATIBILITY_LABELS_PT_BR.get(status, status.value)
        self._compat_label.configure(
            text=f"Compatibilidade: {status_pt}",
            text_color=color_map.get(status, self._tokens.text_secondary),
        )
        self._canvas.set_saved_rois(
            [(eid, (r.x, r.y, r.width, r.height)) for eid, r in profile.elements.items()]
        )
        self._refresh_element_list()
        self._canvas.set_roi(self._ctrl.current_roi, notify=False)
        self._sync_fields_and_preview(self._ctrl.current_roi)
        self._update_bottom_status()

    def _on_image_loaded(self, image_bgr: np.ndarray | None, _label: str, _is_hist: bool) -> None:
        self._canvas.set_image_bgr(image_bgr)
        roi = self._ctrl.current_roi
        self._canvas.set_roi(roi, notify=False)
        self._sync_fields_and_preview(roi)
        self._update_bottom_status()
        self._guided_view.sync_image(image_bgr)

    def _on_references_updated(self, references: list[ElementReference]) -> None:
        prev_ref = self._ref_map.get(self._ref_var.get())
        prev_ref_id = prev_ref.reference_id if prev_ref is not None else None
        self._ref_map.clear()
        opts: list[str] = []
        matched_lbl: str | None = None
        for ref in references:
            pol_pt = POLARITY_LABELS_PT_BR.get(ref.polarity, ref.polarity.value)
            rev = " [Revisar]" if ref.needs_review else ""
            dis = " [Desativada]" if not ref.enabled else ""
            lbl = f"{ref.friendly_name} ({ref.width}x{ref.height}, {pol_pt}){rev}{dis}"
            self._ref_map[lbl] = ref
            opts.append(lbl)
            if prev_ref_id is not None and ref.reference_id == prev_ref_id:
                matched_lbl = lbl
        if not opts:
            opts = ["Nenhuma amostra salva"]
        self._ref_menu.configure(values=opts)
        target_lbl = matched_lbl if matched_lbl is not None else opts[0]
        self._ref_var.set(target_lbl)
        self._on_reference_selected(target_lbl)
        self._refresh_element_list()

    def _on_state_changed(self, _state: CalibrationState, _msg: str) -> None:
        self._sync_action_states()
        self._update_bottom_status()

    def _on_message(self, msg: str, level: str) -> None:
        self._toast(msg, level)

    def _toast(self, msg: str, level: str) -> None:
        if callable(self._notify_toast):
            self._notify_toast(msg, level)

    def _sync_action_states(self) -> None:
        has_prof = self._ctrl.active_profile is not None
        has_img = self._ctrl.active_image_bgr is not None
        has_roi = self._ctrl.current_roi is not None and has_img
        no_pending = not self._ctrl.has_pending_numeric_edit
        can_save = has_prof and has_roi and no_pending and bool(self._ctrl.selected_element_id)
        has_ref_sel = self._ref_var.get() in self._ref_map

        self._btn_save_roi.configure(state="normal" if can_save else "disabled")
        self._btn_save_sample.configure(state="normal" if can_save else "disabled")
        self._btn_update_ref.configure(state="normal" if (can_save and has_ref_sel) else "disabled")
        self._unsaved_badge.configure(
            text="● Alterações não salvas" if self._ctrl.unsaved_changes else ""
        )

    def _update_bottom_status(self) -> None:
        prof = self._ctrl.active_profile
        img = self._ctrl.active_image_bgr
        res_txt = f"{img.shape[1]}x{img.shape[0]}" if img is not None else "Nenhuma"
        prof_txt = prof.name if prof else "Nenhum"
        ref_count = len(prof.references) if prof else 0
        cal_kb = self._ctrl.service.get_calibration_storage_bytes() // 1024
        hist_tag = " [Histórica/Offline]" if self._ctrl.is_historical_image else ""
        self._bottom_label.configure(
            text=(
                f"Estado: {self._ctrl.state.value} | Perfil: {prof_txt} | "
                f"Imagem: {res_txt}{hist_tag} | Amostras: {ref_count} | Espaço calibração: {cal_kb} KB"
            ),
            text_color=self._tokens.text_secondary,
        )
