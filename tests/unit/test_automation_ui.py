"""UI tests for AutomationPanel, ExecutionStatusCard, and AutomationController."""

from __future__ import annotations

import queue
from pathlib import Path

import customtkinter as ctk

from isekai_bot.automation.models import (
    ExecutionMode,
    ForgeWorkflowProgress,
    StepStatus,
    WorkflowState,
)
from isekai_bot.core.paths import AppPaths, ensure_directories, resolve_app_paths
from isekai_bot.platform.windows.window_manager import WindowManager
from isekai_bot.ui.components.automation_panel import AutomationPanel
from isekai_bot.ui.controllers.automation_controller import AutomationController
from isekai_bot.ui.theme.tokens import DARK_TOKENS
from isekai_bot.vision.recognition.color_analyzer import ColorAnalyzer
from isekai_bot.vision.recognition.game_state_detector import GameStateDetector
from isekai_bot.vision.recognition.recognition_service import RecognitionService


def _make_paths(root: Path) -> AppPaths:
    paths = resolve_app_paths(bootstrap_dir=root / "bootstrap", data_root=root / "data")
    ensure_directories(paths)
    return paths


def test_automation_panel_renders_readiness_and_progress(ctk_root: ctk.CTk, tmp_path: Path) -> None:
    paths = _make_paths(tmp_path)
    ui_q: queue.Queue = queue.Queue()
    rec = RecognitionService(paths.calibration_templates_dir)
    ctrl = AutomationController(
        recognition_service=rec,
        state_detector=GameStateDetector(rec, ColorAnalyzer()),
        window_manager=WindowManager(),
        capture_with_reason_fn=lambda: (None, "Sem janela", ""),
        get_window_fn=lambda: None,
        ui_queue=ui_q,
        enable_global_hotkey=False,
    )
    win = ctk.CTkToplevel(ctk_root)
    try:
        panel = AutomationPanel(
            win,
            tokens=DARK_TOKENS,
            controller=ctrl,
            get_active_profile=lambda: None,
            get_connected_window=lambda: None,
            stop_monitoring_if_active=lambda: None,
            on_toast=lambda _m, _l: None,
        )
        panel.refresh_readiness()
        while not ui_q.empty():
            ui_q.get_nowait()()

        assert panel._btn_test_auto.cget("state") == "disabled"
        assert panel._btn_run_once.cget("state") == "disabled"

        prog = ForgeWorkflowProgress(
            run_id="r1",
            mode=ExecutionMode.SIMULATION,
            state=WorkflowState.COMPLETED,
            steps={"identify_auto": StepStatus.CONFIRMED},
            reason="Simulação concluída",
        )
        panel._on_progress(prog)
        assert (
            panel._status_card._step_fields["identify_auto"]._value_label.cget("text")
            == "Confirmado"
        )
    finally:
        ctrl.shutdown()
        win.destroy()
