"""Main desktop window for Isekai Overlord Bot (R0.1.0-A.1)."""

from __future__ import annotations

import contextlib
import logging
import os
import queue
import sys
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from tkinter import filedialog

import customtkinter as ctk

from isekai_bot import APP_NAME, RELEASE_ID
from isekai_bot.core.config import StorageSettings
from isekai_bot.core.logger import LogRecordEntry
from isekai_bot.core.paths import DATA_SUBDIRECTORIES, validate_data_root_path
from isekai_bot.core.state import STATE_LABELS_PT_BR, AppState
from isekai_bot.platform.windows.window_models import WindowCandidate, WindowInfo
from isekai_bot.review.exporter import ExportReviewResult
from isekai_bot.ui.components import (
    ActionButton,
    AutomationPanel,
    CalibrationPanel,
    CapturePreview,
    CustomConfirmDialog,
    DiagnosticField,
    LogPanel,
    RecognitionPanel,
    SectionCard,
    StatusIndicator,
    ToastManager,
)
from isekai_bot.ui.controllers.automation_controller import AutomationController
from isekai_bot.ui.controllers.calibration_controller import CalibrationController
from isekai_bot.ui.controllers.diagnostics_controller import DiagnosticsController, UiCallbacks
from isekai_bot.ui.controllers.recognition_controller import RecognitionController
from isekai_bot.ui.theme.theme_manager import ThemeManager
from isekai_bot.vision.capture_storage import (
    CleanupResult,
    ManagedCaptureEntry,
    StorageStats,
)
from isekai_bot.vision.image_models import CaptureResult

logger = logging.getLogger(__name__)


def _format_window_option(win: WindowInfo, prefix: str = "") -> str:
    proc = win.identity.process_name or "Desconhecido"
    title = win.title.strip() or "(Sem título)"
    if len(title) > 42:
        title = title[:39] + "..."
    return f"{prefix}{title} | {proc} | PID {win.identity.pid} | HWND {win.identity.hwnd}"


class MainWindow(ctk.CTk):
    """Primary diagnostics, storage, and audit interface in Brazilian Portuguese."""

    def __init__(
        self,
        controller: DiagnosticsController,
        theme_manager: ThemeManager,
        ui_queue: queue.Queue[Callable[[], None]],
        log_queue: queue.Queue[LogRecordEntry],
        calibration_controller: CalibrationController | None = None,
        recognition_controller: RecognitionController | None = None,
        automation_controller: AutomationController | None = None,
    ) -> None:
        super().__init__()
        self._controller = controller
        self._calibration_controller = calibration_controller
        self._recognition_controller = recognition_controller
        self._automation_controller = automation_controller
        self._theme_manager = theme_manager
        self._tokens = theme_manager.tokens
        self._ui_queue = ui_queue
        self._log_queue = log_queue
        self._closing = False
        self._after_id: str | None = None

        self._window_map: dict[str, WindowInfo] = {}
        self._selected_option = ctk.StringVar(value="Nenhuma janela carregada")
        self._filter_mode = ctk.StringVar(value="Somente janelas do jogo")

        self._capture_map: dict[str, ManagedCaptureEntry] = {}
        self._selected_capture_var = ctk.StringVar(value="Nenhuma captura gerenciada")
        self._run_checks_var = ctk.BooleanVar(value=True)

        self._configure_window()
        self._build_layout()

        self._controller.bind_callbacks(
            UiCallbacks(
                on_windows_loaded=self._on_windows_loaded,
                on_candidates_detected=self._on_candidates_detected,
                on_window_updated=self._on_window_updated,
                on_capture_completed=self._on_capture_completed,
                on_capture_saved=self._on_capture_saved,
                on_storage_updated=self._on_storage_updated,
                on_storage_message=self._on_storage_message,
                on_audit_completed=self._on_audit_completed,
                on_state_changed=self._on_state_changed,
            )
        )

        self.update_idletasks()
        self._controller.register_own_hwnd(self.winfo_id())
        self._on_state_changed(self._controller.state, "Aguardando seleção de janela.")
        self._poll_queues()
        self._controller.detect_game_async(auto_connect_single=True)
        self._controller.refresh_storage_async()

    def _configure_window(self) -> None:
        cfg = self._controller.config
        self.title(f"{APP_NAME} — {RELEASE_ID}")
        self.geometry(f"{cfg.ui.window_width}x{cfg.ui.window_height}")
        self.minsize(self._tokens.min_window_width, self._tokens.min_window_height)
        self.configure(fg_color=self._tokens.bg_primary)
        self.protocol("WM_DELETE_WINDOW", self._on_close)

    def _build_layout(self) -> None:
        t = self._tokens
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=3)
        self.grid_rowconfigure(2, weight=1)

        self._build_header(t)

        self._tabs = ctk.CTkTabview(
            self,
            fg_color=t.bg_primary,
            segmented_button_fg_color=t.bg_secondary,
            segmented_button_selected_color=t.accent,
            segmented_button_selected_hover_color=t.accent_hover,
            segmented_button_unselected_color=t.surface,
            segmented_button_unselected_hover_color=t.surface_elevated,
            text_color=t.text_primary,
            command=self._on_tab_changed,
        )
        self._tabs.grid(row=1, column=0, sticky="nsew", padx=t.pad_md, pady=(t.pad_xs, t.pad_xs))

        tab_diag = self._tabs.add("Diagnóstico")
        tab_cal = self._tabs.add("Calibração visual")
        tab_rec = self._tabs.add("Reconhecimento visual")
        tab_auto = self._tabs.add("Automação")
        tab_storage = self._tabs.add("Armazenamento")
        tab_audit = self._tabs.add("Auditoria")

        self._build_diagnostics_tab(tab_diag, t)
        self._build_calibration_tab(tab_cal, t)
        self._build_recognition_tab(tab_rec, t)
        self._build_automation_tab(tab_auto, t)
        self._build_storage_tab(tab_storage, t)
        self._build_audit_tab(tab_audit, t)

        self._build_logs_section(t)
        self._build_footer(t)
        self._toasts = ToastManager(self, t)
        self._tabs.set("Automação")
        self._log_panel.set_collapsed(True)

    def _build_header(self, t) -> None:
        header = ctk.CTkFrame(
            self,
            fg_color=t.bg_secondary,
            corner_radius=0,
            border_width=1,
            border_color=t.border,
        )
        header.grid(row=0, column=0, sticky="ew")
        header.grid_columnconfigure(1, weight=1)

        title_box = ctk.CTkFrame(header, fg_color="transparent")
        title_box.grid(row=0, column=0, sticky="w", padx=t.pad_lg, pady=t.pad_md)

        ctk.CTkLabel(
            title_box,
            text=APP_NAME,
            font=(t.font_family, t.font_size_title, "bold"),
            text_color=t.text_primary,
        ).pack(side="left", padx=(0, t.pad_sm))

        ctk.CTkLabel(
            title_box,
            text=RELEASE_ID,
            font=(t.font_mono, t.font_size_small, "bold"),
            text_color=t.accent_hover,
            fg_color=t.surface_elevated,
            corner_radius=t.radius_sm,
            padx=8,
            pady=2,
        ).pack(side="left", padx=(0, t.pad_sm))

        ctk.CTkLabel(
            title_box,
            text="Modo: Diagnóstico",
            font=(t.font_family, t.font_size_small, "bold"),
            text_color=t.info,
            fg_color=t.surface,
            corner_radius=t.radius_sm,
            padx=8,
            pady=2,
        ).pack(side="left")

        self._status_indicator = StatusIndicator(header, t)
        self._status_indicator.grid(row=0, column=2, sticky="e", padx=t.pad_lg, pady=t.pad_md)

    def _build_diagnostics_tab(self, parent: ctk.CTkFrame, t) -> None:
        parent.grid_columnconfigure(0, weight=2)
        parent.grid_columnconfigure(1, weight=3)
        parent.grid_rowconfigure(0, weight=1)

        # Left column: connection + diagnostics
        left = ctk.CTkFrame(parent, fg_color="transparent")
        left.grid(row=0, column=0, sticky="nsew", padx=(0, t.pad_sm), pady=t.pad_xs)
        left.grid_columnconfigure(0, weight=1)
        left.grid_rowconfigure(1, weight=1)

        conn_card = SectionCard(left, "Conexão com o jogo", t)
        conn_card.grid(row=0, column=0, sticky="ew", pady=(0, t.pad_sm))
        conn_card.body.grid_columnconfigure(0, weight=1)

        self._filter_switch = ctk.CTkSegmentedButton(
            conn_card.body,
            values=["Somente janelas do jogo", "Todas as janelas (diagnóstico)"],
            variable=self._filter_mode,
            command=self._on_filter_changed,
            fg_color=t.bg_secondary,
            selected_color=t.accent,
            unselected_color=t.surface_elevated,
            font=(t.font_family, t.font_size_small),
        )
        self._filter_switch.grid(row=0, column=0, sticky="ew", pady=(0, t.pad_xs))

        self._window_menu = ctk.CTkOptionMenu(
            conn_card.body,
            variable=self._selected_option,
            values=["Nenhuma janela carregada"],
            fg_color=t.bg_secondary,
            button_color=t.surface_elevated,
            button_hover_color=t.border,
            dropdown_fg_color=t.surface,
            text_color=t.text_primary,
            font=(t.font_family, t.font_size_body),
            dynamic_resizing=False,
        )
        self._window_menu.grid(row=1, column=0, sticky="ew", pady=(0, t.pad_sm))

        btn_row_1 = ctk.CTkFrame(conn_card.body, fg_color="transparent")
        btn_row_1.grid(row=2, column=0, sticky="ew", pady=(0, t.pad_xs))
        btn_row_1.grid_columnconfigure((0, 1), weight=1)

        self._btn_refresh = ActionButton(
            btn_row_1,
            text="Atualizar janelas",
            tokens=t,
            command=self._on_refresh_clicked,
        )
        self._btn_refresh.grid(row=0, column=0, sticky="ew", padx=(0, t.pad_xs))

        self._btn_detect = ActionButton(
            btn_row_1,
            text="Detectar jogo",
            tokens=t,
            command=self._controller.detect_game_async,
            variant="primary",
        )
        self._btn_detect.grid(row=0, column=1, sticky="ew", padx=(t.pad_xs, 0))

        btn_row_2 = ctk.CTkFrame(conn_card.body, fg_color="transparent")
        btn_row_2.grid(row=3, column=0, sticky="ew", pady=(t.pad_xs, 0))
        btn_row_2.grid_columnconfigure((0, 1), weight=1)

        self._btn_connect = ActionButton(
            btn_row_2,
            text="Conectar",
            tokens=t,
            command=self._on_connect_clicked,
            variant="success",
        )
        self._btn_connect.grid(row=0, column=0, sticky="ew", padx=(0, t.pad_xs))

        self._btn_disconnect = ActionButton(
            btn_row_2,
            text="Desconectar",
            tokens=t,
            command=self._controller.disconnect,
            variant="danger",
        )
        self._btn_disconnect.grid(row=0, column=1, sticky="ew", padx=(t.pad_xs, 0))

        diag_card = SectionCard(left, "Diagnóstico da janela", t)
        diag_card.grid(row=1, column=0, sticky="nsew")
        diag_card.body.grid_columnconfigure(0, weight=1)

        self._diag_fields: dict[str, DiagnosticField] = {}
        field_defs = [
            ("validation", "Identidade"),
            ("title", "Título"),
            ("process", "Processo"),
            ("pid", "PID"),
            ("hwnd", "HWND"),
            ("resolution", "Área cliente"),
            ("position", "Posição"),
            ("monitor", "Monitor"),
            ("dpi", "DPI / Escala"),
            ("visible", "Visível"),
            ("minimized", "Minimizada"),
            ("foreground", "Primeiro plano"),
            ("updated_at", "Última atualização"),
        ]
        for idx, (key, label) in enumerate(field_defs):
            field = DiagnosticField(diag_card.body, label, t)
            field.grid(row=idx, column=0, sticky="ew")
            self._diag_fields[key] = field

        self._btn_refresh_diag = ActionButton(
            diag_card.body,
            text="Atualizar diagnóstico",
            tokens=t,
            command=self._controller.refresh_diagnostics_async,
        )
        self._btn_refresh_diag.grid(row=len(field_defs), column=0, sticky="ew", pady=(t.pad_sm, 0))

        # Right column: capture preview & controls
        capture_card = SectionCard(parent, "Captura visual", t)
        capture_card.grid(row=0, column=1, sticky="nsew", padx=(t.pad_sm, 0), pady=t.pad_xs)
        capture_card.body.grid_columnconfigure(0, weight=1)
        capture_card.body.grid_rowconfigure(1, weight=1)

        toolbar = ctk.CTkFrame(capture_card.body, fg_color="transparent")
        toolbar.grid(row=0, column=0, sticky="ew", pady=(0, t.pad_sm))

        self._btn_capture = ActionButton(
            toolbar,
            text="Capturar tela",
            tokens=t,
            command=self._controller.capture_screen_async,
            variant="primary",
            width=135,
        )
        self._btn_capture.pack(side="left", padx=(0, t.pad_sm))

        self._btn_save_capture = ActionButton(
            toolbar,
            text="Salvar captura",
            tokens=t,
            command=self._controller.save_last_capture_async,
            variant="success",
            width=135,
        )
        self._btn_save_capture.pack(side="left", padx=(0, t.pad_sm))

        self._cap_validity_label = ctk.CTkLabel(
            toolbar,
            text="Estado: Nenhuma captura",
            font=(t.font_family, t.font_size_small, "bold"),
            text_color=t.text_secondary,
        )
        self._cap_validity_label.pack(side="right")

        self._capture_preview = CapturePreview(capture_card.body, t)
        self._capture_preview.grid(row=1, column=0, sticky="nsew", pady=(0, t.pad_sm))

        meta_frame = ctk.CTkFrame(
            capture_card.body, fg_color=t.bg_secondary, corner_radius=t.radius_sm
        )
        meta_frame.grid(row=2, column=0, sticky="ew")
        meta_frame.grid_columnconfigure((0, 1, 2), weight=1)

        self._cap_res_label = ctk.CTkLabel(
            meta_frame,
            text="Resolução: Não disponível",
            font=(t.font_family, t.font_size_small),
            text_color=t.text_secondary,
        )
        self._cap_res_label.grid(row=0, column=0, sticky="w", padx=t.pad_sm, pady=t.pad_xs)

        self._cap_time_label = ctk.CTkLabel(
            meta_frame,
            text="Horário: Não disponível",
            font=(t.font_family, t.font_size_small),
            text_color=t.text_secondary,
        )
        self._cap_time_label.grid(row=0, column=1, sticky="w", padx=t.pad_sm, pady=t.pad_xs)

        self._cap_dur_label = ctk.CTkLabel(
            meta_frame,
            text="Duração: Não disponível",
            font=(t.font_family, t.font_size_small),
            text_color=t.text_secondary,
        )
        self._cap_dur_label.grid(row=0, column=2, sticky="w", padx=t.pad_sm, pady=t.pad_xs)

        self._cap_notice_label = ctk.CTkLabel(
            capture_card.body,
            text="Limitação: MSS captura pixels visíveis da tela; evite sobrepor janelas ao jogo.",
            font=(t.font_family, t.font_size_small),
            text_color=t.text_secondary,
            anchor="w",
            wraplength=560,
            justify="left",
        )
        self._cap_notice_label.grid(row=3, column=0, sticky="ew", pady=(t.pad_xs, 0))

    def _build_calibration_tab(self, parent: ctk.CTkFrame, t) -> None:
        parent.grid_columnconfigure(0, weight=1)
        parent.grid_rowconfigure(0, weight=1)
        if self._calibration_controller is None:
            return
        self._calibration_panel = CalibrationPanel(
            parent,
            tokens=t,
            controller=self._calibration_controller,
            notify_toast=lambda msg, lvl: self._toasts.show(msg, lvl),
            get_connected_window=lambda: self._controller.connected_window,
            on_capture_from_game=lambda: self._calibration_controller.capture_from_game_async(
                window_manager=self._controller._window_manager,
                expected_identity=self._controller._connected_identity,
                capture_service=self._controller._capture_service,
                execution_guard=self._controller._execution_guard,
                app_state=self._controller.state,
            ),
            list_managed_captures=lambda: self._controller._storage_manager.list_captures(),
            resolve_capture_path=lambda entry: (
                (
                    self._controller._storage_manager.paths.protected_dir
                    if entry.protected
                    else self._controller._storage_manager.paths.captures_dir
                )
                / entry.filename
            ),
            get_desired_rarity_id=lambda: (
                self._automation_panel.get_desired_rarity_id()
                if hasattr(self, "_automation_panel")
                else None
            ),
            get_equipment_policy=lambda: (
                self._automation_panel.get_equipment_policy()
                if hasattr(self, "_automation_panel")
                else None
            ),
            on_return_to_automation=lambda: (
                self._tabs.set("Automação") if hasattr(self, "_tabs") else None
            ),
            is_automation_running=lambda: (
                self._automation_controller.is_running
                if self._automation_controller is not None
                else False
            ),
            capture_live_with_reason=self._controller.capture_live_frame_with_reason,
            recognition_service=(
                self._recognition_controller.recognition_service
                if self._recognition_controller is not None
                else None
            ),
            on_profile_changed_external=self._on_shared_profile_changed,
            journey_progress_file=self._controller.paths.metadata_dir / "guided_progress.json",
            initial_profile_id=self._controller.config.ui.last_profile_id,
        )
        self._calibration_panel.grid(row=0, column=0, sticky="nsew")

    def _build_recognition_tab(self, parent: ctk.CTkFrame, t) -> None:
        parent.grid_columnconfigure(0, weight=1)
        parent.grid_rowconfigure(0, weight=1)
        if self._recognition_controller is None or self._calibration_controller is None:
            ctk.CTkLabel(
                parent,
                text="Motor de reconhecimento visual indisponível.",
                text_color=t.text_secondary,
            ).grid(row=0, column=0, padx=t.pad_lg, pady=t.pad_lg)
            return

        self._recognition_panel = RecognitionPanel(
            parent,
            tokens=t,
            controller=self._recognition_controller,
            calibration_service=self._calibration_controller.service,
            get_active_profile=lambda: self._calibration_controller.active_profile,
            get_connected_window=lambda: self._controller.connected_window,
            capture_live_bgr=self._controller.capture_live_frame_bgr,
            capture_live_with_reason=self._controller.capture_live_frame_with_reason,
            get_session_id=lambda: (
                self._controller.connected_window.identity.session_id
                if self._controller.connected_window is not None
                else ""
            ),
            on_toast=lambda m, lvl: self._toasts.show(m, lvl),
            on_rarity_synced=lambda lbl: (
                self._automation_panel.set_selected_rarity_label(lbl)
                if hasattr(self, "_automation_panel")
                else None
            ),
        )
        self._recognition_panel.grid(row=0, column=0, sticky="nsew")

    def _build_automation_tab(self, parent: ctk.CTkFrame, t) -> None:
        parent.grid_columnconfigure(0, weight=1)
        parent.grid_rowconfigure(0, weight=1)
        if self._automation_controller is None or self._calibration_controller is None:
            ctk.CTkLabel(
                parent,
                text="Motor de automação indisponível.",
                text_color=t.text_secondary,
            ).grid(row=0, column=0, padx=t.pad_lg, pady=t.pad_lg)
            return

        self._automation_panel = AutomationPanel(
            parent,
            tokens=t,
            controller=self._automation_controller,
            get_active_profile=lambda: self._calibration_controller.active_profile,
            get_connected_window=lambda: self._controller.connected_window,
            stop_monitoring_if_active=lambda: (
                self._recognition_controller.stop_monitoring(
                    "Monitoramento pausado pela automação."
                )
                if self._recognition_controller is not None
                else None
            ),
            on_toast=lambda m, lvl: self._toasts.show(m, lvl),
            on_detect_and_connect=lambda: self._controller.detect_game_async(
                auto_connect_single=True
            ),
            on_disconnect=self._controller.disconnect,
            list_profiles=lambda: (
                self._calibration_controller.service.profiles_repo.list_profiles()
            ),
            on_select_profile=lambda pid: (
                self._calibration_controller.set_active_profile(
                    pid, self._controller.connected_window
                ),
                setattr(self._controller.config.ui, "last_profile_id", pid),
            ),
            capture_preview_fn=self._capture_automation_preview,
            on_rarity_synced=lambda lbl: (
                self._recognition_panel.set_selected_rarity_label(lbl)
                if hasattr(self, "_recognition_panel")
                else None
            ),
            on_open_calibration=self._open_calibration_for_missing,
            recognize_preview_fn=self._recognize_automation_preview,
        )
        self._automation_panel.grid(row=0, column=0, sticky="nsew")

    def _recognize_automation_preview(self, cap) -> object | None:
        if self._recognition_controller is None or self._calibration_controller is None:
            return None
        prof = self._calibration_controller.active_profile
        if prof is None:
            return None
        rarity_id = (
            self._automation_panel.cached_desired_rarity_id
            if hasattr(self, "_automation_panel")
            else "rarity.legendary"
        )
        session_id = ""
        if getattr(cap, "window_identity", None) is not None:
            session_id = cap.window_identity.session_id or ""
        try:
            return self._recognition_controller.state_detector.detect_state(
                frame_bgr=cap.image_bgr,
                profile=prof,
                session_id=session_id,
                window=getattr(cap, "window_info", None),
                selected_rarity_element_id=rarity_id,
            )
        except Exception as exc:
            logger.warning("Falha ao reconhecer prévia operacional: %s", exc)
            raise

    def _on_shared_profile_changed(self, profile) -> None:
        if profile is not None:
            self._controller.config.ui.last_profile_id = profile.profile_id
            with contextlib.suppress(Exception):
                self._controller._config_manager.save(self._controller.config)
        if hasattr(self, "_automation_panel"):
            self._automation_panel.refresh_readiness()

    def _open_calibration_for_missing(self) -> None:
        if hasattr(self, "_tabs"):
            self._tabs.set("Calibração visual")
        if not hasattr(self, "_calibration_panel") or self._calibration_controller is None:
            return
        prof = self._calibration_controller.active_profile
        from isekai_bot.vision.calibration.guided_wizard import GuidedCalibrationWizard

        wizard = GuidedCalibrationWizard(
            self._calibration_controller.service.catalog,
            templates_dir=self._calibration_controller.service._paths.calibration_templates_dir,
        )
        desired_rarity = (
            self._automation_panel.get_desired_rarity_id()
            if hasattr(self, "_automation_panel")
            else None
        )
        policy = (
            self._automation_panel.get_equipment_policy()
            if hasattr(self, "_automation_panel")
            else None
        )
        step = wizard.next_step(
            prof,
            desired_rarity_id=desired_rarity,
            equipment_policy=str(getattr(policy, "value", policy)) if policy is not None else None,
        )
        if step is not None:
            self._calibration_panel.open_guided_step_for_element(step.element_id)
        if self._controller.connected_window is not None:
            bgr, _reason, _bk = self._controller.capture_live_frame_with_reason()
            if bgr is not None:
                self._calibration_controller.load_live_capture(
                    bgr, "Captura diagnóstica da Automação"
                )

    def _capture_automation_preview(self) -> tuple[object | None, str]:
        return self._controller.capture_preview_result()

    def _build_storage_tab(self, parent: ctk.CTkFrame, t) -> None:
        parent.grid_columnconfigure((0, 1), weight=1)
        parent.grid_rowconfigure(0, weight=1)

        left_scroll = ctk.CTkScrollableFrame(parent, fg_color="transparent")
        left_scroll.grid(row=0, column=0, sticky="nsew", padx=(0, t.pad_sm), pady=t.pad_xs)
        left_scroll.grid_columnconfigure(0, weight=1)

        right_scroll = ctk.CTkScrollableFrame(parent, fg_color="transparent")
        right_scroll.grid(row=0, column=1, sticky="nsew", padx=(t.pad_sm, 0), pady=t.pad_xs)
        right_scroll.grid_columnconfigure(0, weight=1)

        # Directory & Indicators card
        dir_card = SectionCard(left_scroll, "Gerenciamento de armazenamento", t)
        dir_card.grid(row=0, column=0, sticky="nsew")
        dir_card.body.grid_columnconfigure(0, weight=1)

        self._storage_root_label = ctk.CTkLabel(
            dir_card.body,
            text=f"Diretório atual: {self._controller.paths.data_root}",
            font=(t.font_mono, t.font_size_small),
            text_color=t.text_primary,
            anchor="w",
            wraplength=460,
            justify="left",
        )
        self._storage_root_label.grid(row=0, column=0, sticky="ew", pady=(0, t.pad_xs))

        dir_btns = ctk.CTkFrame(dir_card.body, fg_color="transparent")
        dir_btns.grid(row=1, column=0, sticky="ew", pady=(0, t.pad_sm))

        ActionButton(
            dir_btns,
            text="Selecionar pasta",
            tokens=t,
            command=self._on_select_data_root,
            variant="primary",
            width=145,
        ).pack(side="left", padx=(0, t.pad_sm))

        ActionButton(
            dir_btns,
            text="Abrir pasta",
            tokens=t,
            command=lambda: self._open_folder(self._controller.paths.data_root),
            width=120,
        ).pack(side="left", padx=(0, t.pad_sm))

        ActionButton(
            dir_btns,
            text="Atualizar indicadores",
            tokens=t,
            command=self._controller.refresh_storage_async,
            width=155,
        ).pack(side="left")

        self._storage_fields: dict[str, DiagnosticField] = {}
        for idx, (key, label) in enumerate(
            [
                ("availability", "Disponibilidade"),
                ("free_disk", "Espaço livre"),
                ("temp_count", "Capturas temporárias"),
                ("prot_count", "Capturas protegidas"),
                ("total_size", "Consumo total"),
                ("limits", "Limites configurados"),
                ("retention_state", "Retenção automática"),
                ("last_cleanup", "Última limpeza"),
                ("process_ram", "Memória do bot"),
            ],
            start=2,
        ):
            f = DiagnosticField(dir_card.body, label, t)
            f.grid(row=idx, column=0, sticky="ew")
            self._storage_fields[key] = f

        self._storage_msg_label = ctk.CTkLabel(
            dir_card.body,
            text="",
            font=(t.font_family, t.font_size_small),
            text_color=t.text_secondary,
            anchor="w",
            wraplength=460,
            justify="left",
        )
        self._storage_msg_label.grid(row=12, column=0, sticky="ew", pady=(t.pad_xs, 0))

        # Retention settings & Protected captures card
        cfg_card = SectionCard(right_scroll, "Política de retenção e capturas protegidas", t)
        cfg_card.grid(row=0, column=0, sticky="nsew")
        cfg_card.body.grid_columnconfigure(1, weight=1)

        s = self._controller.config.storage
        self._ret_enabled_var = ctk.BooleanVar(value=s.retention_enabled)
        self._cleanup_startup_var = ctk.BooleanVar(value=s.cleanup_on_startup)
        self._cleanup_save_var = ctk.BooleanVar(value=s.cleanup_after_save)
        self._max_cap_var = ctk.StringVar(value=str(s.max_saved_captures))
        self._max_mb_var = ctk.StringVar(value=str(s.max_storage_mb))
        self._min_free_var = ctk.StringVar(value=str(s.min_free_disk_mb))

        ctk.CTkCheckBox(
            cfg_card.body,
            text="Ativar retenção automática (FIFO)",
            variable=self._ret_enabled_var,
            font=(t.font_family, t.font_size_body),
        ).grid(row=0, column=0, columnspan=2, sticky="w", pady=2)

        ctk.CTkCheckBox(
            cfg_card.body,
            text="Limpeza automática na inicialização",
            variable=self._cleanup_startup_var,
            font=(t.font_family, t.font_size_body),
        ).grid(row=1, column=0, columnspan=2, sticky="w", pady=2)

        ctk.CTkCheckBox(
            cfg_card.body,
            text="Limpeza automática após salvamento",
            variable=self._cleanup_save_var,
            font=(t.font_family, t.font_size_body),
        ).grid(row=2, column=0, columnspan=2, sticky="w", pady=(2, t.pad_sm))

        for row_idx, (lbl, var) in enumerate(
            [
                ("Máx. capturas temporárias:", self._max_cap_var),
                ("Limite de armazenamento (MB):", self._max_mb_var),
                ("Reserva mínima livre (MB):", self._min_free_var),
            ],
            start=3,
        ):
            ctk.CTkLabel(
                cfg_card.body,
                text=lbl,
                font=(t.font_family, t.font_size_body),
                text_color=t.text_secondary,
                anchor="w",
            ).grid(row=row_idx, column=0, sticky="w", padx=(0, t.pad_sm), pady=2)
            ctk.CTkEntry(
                cfg_card.body,
                textvariable=var,
                width=110,
                fg_color=t.bg_secondary,
                border_color=t.border,
            ).grid(row=row_idx, column=1, sticky="w", pady=2)

        ret_btns = ctk.CTkFrame(cfg_card.body, fg_color="transparent")
        ret_btns.grid(row=6, column=0, columnspan=2, sticky="ew", pady=(t.pad_sm, t.pad_sm))

        ActionButton(
            ret_btns,
            text="Salvar configurações",
            tokens=t,
            command=self._on_save_storage_settings,
            variant="success",
            width=155,
        ).pack(side="left", padx=(0, t.pad_xs))

        ActionButton(
            ret_btns,
            text="Aplicar retenção agora",
            tokens=t,
            command=self._controller.apply_retention_async,
            variant="primary",
            width=165,
        ).pack(side="left", padx=(0, t.pad_xs))

        ActionButton(
            ret_btns,
            text="Limpar temporárias",
            tokens=t,
            command=self._on_clear_temporary_clicked,
            variant="danger",
            width=145,
        ).pack(side="left")

        ctk.CTkLabel(
            cfg_card.body,
            text="Capturas gerenciadas (proteger / remover proteção):",
            font=(t.font_family, t.font_size_body, "bold"),
            text_color=t.text_primary,
            anchor="w",
        ).grid(row=7, column=0, columnspan=2, sticky="w", pady=(t.pad_sm, t.pad_xs))

        self._capture_menu = ctk.CTkOptionMenu(
            cfg_card.body,
            variable=self._selected_capture_var,
            values=["Nenhuma captura gerenciada"],
            fg_color=t.bg_secondary,
            button_color=t.surface_elevated,
            button_hover_color=t.border,
            dropdown_fg_color=t.surface,
            font=(t.font_family, t.font_size_small),
            dynamic_resizing=False,
        )
        self._capture_menu.grid(row=8, column=0, columnspan=2, sticky="ew", pady=(0, t.pad_xs))

        prot_btns = ctk.CTkFrame(cfg_card.body, fg_color="transparent")
        prot_btns.grid(row=9, column=0, columnspan=2, sticky="ew")

        ActionButton(
            prot_btns,
            text="Proteger captura",
            tokens=t,
            command=lambda: self._on_toggle_protection(True),
            variant="success",
            width=155,
        ).pack(side="left", padx=(0, t.pad_sm))

        ActionButton(
            prot_btns,
            text="Remover proteção",
            tokens=t,
            command=lambda: self._on_toggle_protection(False),
            variant="secondary",
            width=155,
        ).pack(side="left")

    def _build_audit_tab(self, parent: ctk.CTkFrame, t) -> None:
        parent.grid_columnconfigure(0, weight=1)
        parent.grid_rowconfigure(0, weight=1)

        audit_card = SectionCard(parent, "Auditoria técnica e exportação de revisão", t)
        audit_card.grid(row=0, column=0, sticky="nsew", pady=t.pad_xs)
        audit_card.body.grid_columnconfigure(0, weight=1)

        self._audit_fields: dict[str, DiagnosticField] = {}
        for idx, (key, label) in enumerate(
            [
                ("version", "Versão atual"),
                ("export_dir", "Diretório de exportação"),
                ("last_zip", "Último pacote gerado"),
                ("checks_state", "Estado das verificações"),
                ("last_date", "Data da última exportação"),
            ]
        ):
            f = DiagnosticField(audit_card.body, label, t)
            f.grid(row=idx, column=0, sticky="ew")
            self._audit_fields[key] = f

        self._audit_fields["version"].set_value(RELEASE_ID)
        self._audit_fields["export_dir"].set_value(str(self._controller.paths.review_dir))

        ctk.CTkCheckBox(
            audit_card.body,
            text="Executar verificações (ruff, pytest, pip check) antes de exportar",
            variable=self._run_checks_var,
            font=(t.font_family, t.font_size_body),
        ).grid(row=5, column=0, sticky="w", pady=(t.pad_md, t.pad_sm))

        audit_btns = ctk.CTkFrame(audit_card.body, fg_color="transparent")
        audit_btns.grid(row=6, column=0, sticky="ew")

        self._btn_export_audit = ActionButton(
            audit_btns,
            text="Gerar pacote de auditoria",
            tokens=t,
            command=self._on_export_audit_clicked,
            variant="primary",
            width=210,
        )
        self._btn_export_audit.pack(side="left", padx=(0, t.pad_sm))

        ActionButton(
            audit_btns,
            text="Abrir pasta de auditoria",
            tokens=t,
            command=lambda: self._open_folder(self._controller.paths.review_dir),
            width=190,
        ).pack(side="left")

        self._audit_status_label = ctk.CTkLabel(
            audit_card.body,
            text="O pacote ZIP inclui código allowlisted, evidências Git, SOURCE_MAP, SOURCE_BUNDLE e MANIFEST com SHA-256.",
            font=(t.font_family, t.font_size_small),
            text_color=t.text_secondary,
            anchor="w",
            wraplength=760,
            justify="left",
        )
        self._audit_status_label.grid(row=7, column=0, sticky="ew", pady=(t.pad_md, 0))

    def _build_logs_section(self, t) -> None:
        self._log_panel = LogPanel(
            self,
            tokens=t,
            on_open_folder=lambda: self._open_folder(self._controller.paths.logs_dir),
            max_lines=self._controller.config.ui.max_log_lines,
            on_toggle_collapse=self._on_logs_collapsed_changed,
        )
        self._log_panel.grid(row=2, column=0, sticky="nsew", padx=t.pad_md, pady=(0, t.pad_xs))

    def _on_logs_collapsed_changed(self, collapsed: bool) -> None:
        self.grid_rowconfigure(2, weight=0 if collapsed else 1)

    def _on_tab_changed(self) -> None:
        if self._tabs.get() in {"Calibração visual", "Reconhecimento visual", "Automação"}:
            self._log_panel.set_collapsed(True)
        if (
            self._tabs.get() == "Reconhecimento visual"
            and self._recognition_controller is not None
            and self._calibration_controller is not None
        ):
            self._recognition_controller.inspect_readiness(
                self._calibration_controller.active_profile,
                window=self._controller.connected_window,
            )
        if self._tabs.get() == "Automação" and hasattr(self, "_automation_panel"):
            self._automation_panel.refresh_readiness()

    def _build_footer(self, t) -> None:
        footer = ctk.CTkFrame(
            self,
            fg_color=t.bg_secondary,
            corner_radius=0,
            border_width=1,
            border_color=t.border,
        )
        footer.grid(row=3, column=0, sticky="ew")
        footer.grid_columnconfigure(1, weight=1)

        self._footer_state = ctk.CTkLabel(
            footer,
            text=f"{RELEASE_ID} | Estado: DISCONNECTED",
            font=(t.font_mono, t.font_size_small),
            text_color=t.text_secondary,
        )
        self._footer_state.grid(row=0, column=0, sticky="w", padx=t.pad_lg, pady=t.pad_xs)

        self._footer_message = ctk.CTkLabel(
            footer,
            text="Pronto para diagnóstico.",
            font=(t.font_family, t.font_size_small),
            text_color=t.text_primary,
            anchor="e",
        )
        self._footer_message.grid(row=0, column=1, sticky="ew", padx=t.pad_lg, pady=t.pad_xs)

    def _on_filter_changed(self, value: str) -> None:
        self._controller.refresh_windows_async(game_only=(value == "Somente janelas do jogo"))

    def _on_refresh_clicked(self) -> None:
        game_only = self._filter_mode.get() == "Somente janelas do jogo"
        self._controller.refresh_windows_async(game_only=game_only)

    def _on_connect_clicked(self) -> None:
        window = self._window_map.get(self._selected_option.get())
        self._controller.connect_to_window(window)

    def _on_windows_loaded(self, windows: list[WindowInfo], message: str) -> None:
        self._window_map.clear()
        options: list[str] = []
        for win in windows:
            label = _format_window_option(win)
            self._window_map[label] = win
            options.append(label)

        if not options:
            options = ["Nenhuma janela encontrada"]
        self._window_menu.configure(values=options)
        if self._selected_option.get() not in self._window_map:
            self._selected_option.set(options[0])
        self._footer_message.configure(text=message)
        self._sync_button_states()

    def _on_candidates_detected(self, candidates: list[WindowCandidate], message: str) -> None:
        self._window_map.clear()
        options: list[str] = []
        for cand in candidates:
            label = _format_window_option(cand.window, prefix="[JOGO] ")
            self._window_map[label] = cand.window
            options.append(label)

        if not options:
            options = ["Jogo não localizado"]
        self._window_menu.configure(values=options)
        self._selected_option.set(options[0])
        self._footer_message.configure(text=message)
        self._sync_button_states()

    def _on_window_updated(self, window: WindowInfo | None, is_validated_game: bool) -> None:
        if self._calibration_controller is not None:
            self._calibration_controller.refresh_compatibility(window)
        if hasattr(self, "_automation_panel"):
            self._automation_panel.refresh_readiness()
        if window is None:
            for field in self._diag_fields.values():
                field.set_value(None)
            return

        self._diag_fields["validation"].set_value(
            "Jogo validado (canônico)" if is_validated_game else "Genérica (não validada como jogo)"
        )
        self._diag_fields["title"].set_value(window.title)
        self._diag_fields["process"].set_value(window.identity.process_name)
        self._diag_fields["pid"].set_value(str(window.identity.pid))
        self._diag_fields["hwnd"].set_value(hex(window.identity.hwnd))
        self._diag_fields["resolution"].set_value(
            f"{window.geometry.client_width} x {window.geometry.client_height}"
        )
        self._diag_fields["position"].set_value(
            f"({window.geometry.client_left}, {window.geometry.client_top})"
        )

        if window.monitor is not None:
            primary_tag = " [Principal]" if window.monitor.is_primary else ""
            self._diag_fields["monitor"].set_value(
                f"{window.monitor.name} ({window.monitor.width}x{window.monitor.height}){primary_tag}"
            )
            if window.monitor.dpi_x and window.monitor.scale_percent:
                self._diag_fields["dpi"].set_value(
                    f"{window.monitor.dpi_x} DPI ({window.monitor.scale_percent}%)"
                )
            else:
                self._diag_fields["dpi"].set_value(None)
        else:
            self._diag_fields["monitor"].set_value(None)
            self._diag_fields["dpi"].set_value(None)

        self._diag_fields["visible"].set_value("Sim" if window.state.is_visible else "Não")
        self._diag_fields["minimized"].set_value("Sim" if window.state.is_minimized else "Não")
        self._diag_fields["foreground"].set_value("Sim" if window.state.is_foreground else "Não")
        self._diag_fields["updated_at"].set_value(window.updated_at.strftime("%H:%M:%S"))

    def _on_capture_completed(
        self,
        result: CaptureResult | None,
        error_msg: str | None,
        validity_state: str,
    ) -> None:
        state_labels = {
            "NONE": ("Estado: Nenhuma captura", self._tokens.text_secondary),
            "VALID": ("Estado: Captura válida", self._tokens.success),
            "OBSOLETE": ("Estado: Captura obsoleta (invalidada)", self._tokens.warning),
            "FAILED": ("Estado: Falha de captura", self._tokens.error),
        }
        lbl_text, lbl_color = state_labels.get(
            validity_state, ("Estado: Nenhuma captura", self._tokens.text_secondary)
        )
        self._cap_validity_label.configure(text=lbl_text, text_color=lbl_color)

        if error_msg:
            self._capture_preview.clear()
            self._cap_notice_label.configure(text=error_msg, text_color=self._tokens.error)
            self._sync_button_states()
            return

        if result is None or not result.is_success:
            self._capture_preview.clear()
            self._cap_res_label.configure(text="Resolução: Não disponível")
            self._cap_time_label.configure(text="Horário: Não disponível")
            self._cap_dur_label.configure(text="Duração: Não disponível")
            self._cap_notice_label.configure(
                text="Limitação: MSS captura pixels visíveis da tela; evite sobrepor janelas ao jogo.",
                text_color=self._tokens.text_secondary,
            )
            self._sync_button_states()
            return

        self._capture_preview.set_capture(result)
        self._cap_res_label.configure(text=f"Resolução: {result.width} x {result.height}")
        self._cap_time_label.configure(text=f"Horário: {result.timestamp.strftime('%H:%M:%S')}")
        self._cap_dur_label.configure(text=f"Duração: {result.duration_ms:.2f} ms")
        self._cap_notice_label.configure(
            text=result.warning_message or "",
            text_color=self._tokens.warning
            if result.warning_message
            else self._tokens.text_secondary,
        )
        self._sync_button_states()

    def _on_capture_saved(self, entry: ManagedCaptureEntry, cleanup: CleanupResult | None) -> None:
        extra = f" | {cleanup.summary}" if cleanup and cleanup.removed_count > 0 else ""
        self._cap_notice_label.configure(
            text=f"Captura salva: {entry.rel_path} ({entry.size_bytes // 1024} KB){extra}",
            text_color=self._tokens.success,
        )

    def _on_select_data_root(self) -> None:
        chosen = filedialog.askdirectory(title="Selecionar diretório raiz de dados do bot")
        if not chosen:
            return
        validation = validate_data_root_path(chosen)
        if not validation.is_valid or validation.resolved_path is None:
            self._toasts.show(validation.reason, "error")
            return

        sub_list = "\n".join(f"  - {name}/" for name in DATA_SUBDIRECTORIES)
        confirmed = CustomConfirmDialog.ask_confirm(
            self,
            self._tokens,
            "Confirmar alteração de diretório",
            f"Novo diretório selecionado:\n{validation.resolved_path}\n"
            f"Espaço livre: {validation.free_mb:.1f} MB\n\n"
            f"Subdiretórios gerenciados que serão criados:\n{sub_list}\n\n"
            "Os dados no diretório anterior serão preservados intactos (Opção A).\n"
            "Deseja aplicar esta alteração?",
            confirm_label="Aplicar",
        )
        if confirmed:
            self._controller.change_data_root(validation.resolved_path)

    def _on_save_storage_settings(self) -> None:
        try:
            max_cap = int(self._max_cap_var.get().strip())
            max_mb = int(self._max_mb_var.get().strip())
            min_free = int(self._min_free_var.get().strip())
            if max_cap < 1 or max_mb < 1 or min_free < 64:
                raise ValueError("Use valores positivos (reserva mínima >= 64 MB).")
        except ValueError as exc:
            self._toasts.show(f"Configuração inválida: {exc}", "error")
            return

        new_settings = StorageSettings(
            data_root=self._controller.config.storage.data_root,
            retention_enabled=self._ret_enabled_var.get(),
            max_saved_captures=max_cap,
            max_storage_mb=max_mb,
            retention_policy="oldest_first",
            cleanup_on_startup=self._cleanup_startup_var.get(),
            cleanup_after_save=self._cleanup_save_var.get(),
            auto_save_enabled=False,
            min_free_disk_mb=min_free,
        )
        self._controller.update_storage_settings(new_settings)

    def _on_clear_temporary_clicked(self) -> None:
        plan = self._controller.plan_clear_temporary()
        if plan.file_count == 0:
            self._toasts.show("Não há capturas temporárias elegíveis.", "info")
            return
        mb = plan.bytes_to_free / (1024 * 1024)
        confirmed = CustomConfirmDialog.ask_confirm(
            self,
            self._tokens,
            "Confirmar limpeza de capturas temporárias",
            f"Arquivos elegíveis: {plan.file_count}\n"
            f"Espaço estimado a liberar: {mb:.2f} MB\n"
            f"Diretório afetado: {plan.target_directory}\n\n"
            "Capturas protegidas e arquivos externos serão preservados.\n"
            "Deseja prosseguir?",
            destructive=True,
            confirm_label="Limpar",
        )
        if confirmed:
            self._controller.clear_temporary_async(plan)

    def _on_toggle_protection(self, protect: bool) -> None:
        entry = self._capture_map.get(self._selected_capture_var.get())
        if entry is None:
            return
        if not protect:
            confirmed = CustomConfirmDialog.ask_confirm(
                self,
                self._tokens,
                "Remover proteção",
                f"Ao remover a proteção de '{entry.filename}', ela voltará a participar da política de retenção FIFO.\nContinuar?",
                destructive=False,
                confirm_label="Remover",
            )
            if not confirmed:
                return
        self._controller.toggle_protection_async(entry.capture_id, protect)

    def _on_storage_updated(
        self,
        stats: StorageStats,
        captures: list[ManagedCaptureEntry],
        ram_mb: float | None,
    ) -> None:
        self._storage_root_label.configure(text=f"Diretório atual: {stats.data_root}")
        self._audit_fields["export_dir"].set_value(str(self._controller.paths.review_dir))

        self._storage_fields["availability"].set_value("Disponível e gravável")
        self._storage_fields["free_disk"].set_value(
            f"{stats.free_disk_bytes / (1024 * 1024):.1f} MB"
        )
        self._storage_fields["temp_count"].set_value(
            f"{stats.temporary_count} ({stats.temporary_bytes / (1024 * 1024):.2f} MB)"
        )
        self._storage_fields["prot_count"].set_value(
            f"{stats.protected_count} ({stats.protected_bytes / (1024 * 1024):.2f} MB)"
        )
        self._storage_fields["total_size"].set_value(
            f"{stats.total_dir_bytes / (1024 * 1024):.2f} MB"
        )
        self._storage_fields["limits"].set_value(
            f"{stats.max_saved_captures} arq. | {stats.max_storage_mb} MB | Reserva {stats.min_free_disk_mb} MB"
        )
        self._storage_fields["retention_state"].set_value(
            "Ativada (FIFO)" if stats.retention_enabled else "Desativada"
        )
        self._storage_fields["last_cleanup"].set_value(
            f"{stats.last_cleanup_at} — {stats.last_cleanup_summary}"
            if stats.last_cleanup_at
            else "Nenhuma nesta sessão"
        )
        self._storage_fields["process_ram"].set_value(
            f"{ram_mb:.1f} MiB (Working Set)" if ram_mb is not None else None
        )

        self._capture_map.clear()
        cap_options: list[str] = []
        for entry in captures:
            tag = "[PROTEGIDA]" if entry.protected else "[TEMP]"
            label = f"{tag} {entry.filename} ({entry.width}x{entry.height}, {entry.size_bytes // 1024} KB)"
            self._capture_map[label] = entry
            cap_options.append(label)
        if not cap_options:
            cap_options = ["Nenhuma captura gerenciada"]
        self._capture_menu.configure(values=cap_options)
        if self._selected_capture_var.get() not in self._capture_map:
            self._selected_capture_var.set(cap_options[0])

    def _on_storage_message(self, message: str, is_error: bool) -> None:
        self._storage_msg_label.configure(
            text=message,
            text_color=self._tokens.error if is_error else self._tokens.success,
        )

    def _on_export_audit_clicked(self) -> None:
        self._btn_export_audit.configure(state="disabled")
        self._audit_status_label.configure(
            text="Gerando e validando pacote de auditoria...",
            text_color=self._tokens.info,
        )
        self._controller.export_audit_async(run_checks=self._run_checks_var.get())

    def _on_audit_completed(self, result: ExportReviewResult | None, error: str | None) -> None:
        self._btn_export_audit.configure(state="normal")
        if error or result is None:
            self._audit_status_label.configure(
                text=f"Falha na exportação: {error}",
                text_color=self._tokens.error,
            )
            return

        self._audit_fields["last_zip"].set_value(str(result.zip_path))
        self._audit_fields["checks_state"].set_value(
            "Aprovadas"
            if result.checks_passed is True
            else "Reprovadas"
            if result.checks_passed is False
            else "Não executadas na exportação"
        )
        self._audit_fields["last_date"].set_value(datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
        self._audit_status_label.configure(
            text=(
                f"Pacote validado: {result.zip_path.name} | {result.file_count} arquivos | "
                f"{result.compressed_bytes // 1024} KB | SHA-256: {result.sha256[:16]}..."
            ),
            text_color=self._tokens.success,
        )

    def _on_state_changed(self, state: AppState, message: str) -> None:
        tone_map = {
            AppState.DISCONNECTED: "neutral",
            AppState.DETECTING: "info",
            AppState.CONNECTED: "success",
            AppState.CAPTURING: "info",
            AppState.WINDOW_UNAVAILABLE: "warning",
            AppState.ERROR: "error",
        }
        self._status_indicator.set_status(
            STATE_LABELS_PT_BR[state],
            tone=tone_map.get(state, "neutral"),
        )
        self._footer_state.configure(text=f"{RELEASE_ID} | Estado: {state.value}")
        self._footer_message.configure(text=message)
        if state in (AppState.DISCONNECTED, AppState.WINDOW_UNAVAILABLE, AppState.ERROR):
            if self._recognition_controller is not None:
                self._recognition_controller.invalidate_session(
                    f"Sessão encerrada ou indisponível ({state.value})."
                )
            if self._automation_controller is not None:
                self._automation_controller.stop(
                    f"Workflow encerrado: sessão indisponível ({state.value})."
                )
            if hasattr(self, "_automation_panel"):
                self._automation_panel.revoke_real_authorization(
                    "Autorização real revogada por alteração da sessão."
                )
        self._sync_button_states()

    def _sync_button_states(self) -> None:
        state = self._controller.state
        has_selection = self._selected_option.get() in self._window_map
        is_connected = state == AppState.CONNECTED
        is_busy = state in (AppState.DETECTING, AppState.CAPTURING)
        has_capture = (
            self._controller.last_capture is not None and self._controller.last_capture.is_success
        )

        self._btn_refresh.configure(state="disabled" if is_busy else "normal")
        self._btn_detect.configure(state="disabled" if is_busy or is_connected else "normal")
        self._btn_connect.configure(
            state="normal" if (not is_connected and not is_busy and has_selection) else "disabled"
        )
        self._btn_disconnect.configure(state="normal" if is_connected else "disabled")
        self._btn_refresh_diag.configure(state="normal" if is_connected else "disabled")
        self._btn_capture.configure(state="normal" if is_connected else "disabled")
        self._btn_save_capture.configure(
            state="normal" if (has_capture and state != AppState.CAPTURING) else "disabled"
        )

    @staticmethod
    def _open_folder(folder: Path) -> None:
        folder.mkdir(parents=True, exist_ok=True)
        if sys.platform == "win32":
            os.startfile(str(folder))

    def _poll_queues(self) -> None:
        if self._closing:
            return
        while True:
            try:
                fn = self._ui_queue.get_nowait()
                fn()
            except queue.Empty:
                break

        while True:
            try:
                entry = self._log_queue.get_nowait()
                self._log_panel.append_entry(entry)
                if self._log_panel.is_collapsed and entry.level in {"ERROR", "CRITICAL"}:
                    self._toasts.show(entry.message, "error")
            except queue.Empty:
                break

        self._after_id = self.after(60, self._poll_queues)

    def _on_close(self) -> None:
        if (
            self._calibration_controller is not None
            and hasattr(self, "_calibration_panel")
            and not self._calibration_panel._confirm_unsaved_or_save()
        ):
            return
        self._closing = True
        if hasattr(self, "_automation_panel"):
            self._automation_panel.shutdown_preview()
        if self._after_id is not None:
            with contextlib.suppress(Exception):
                self.after_cancel(self._after_id)
        with contextlib.suppress(Exception):
            self._controller.persist_window_size(self.winfo_width(), self.winfo_height())
        logger.info("Encerrando %s (%s).", APP_NAME, RELEASE_ID)
        if self._calibration_controller is not None:
            self._calibration_controller.shutdown()
        if self._recognition_controller is not None:
            self._recognition_controller.shutdown()
        if self._automation_controller is not None:
            self._automation_controller.shutdown()
        self._controller.shutdown()
        self.destroy()
