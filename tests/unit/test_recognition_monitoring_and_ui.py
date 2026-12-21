"""Tests for RecognitionController session guards, DetectionOverlay, and RecognitionPanel."""

from __future__ import annotations

import queue
from pathlib import Path

import customtkinter as ctk
import numpy as np

from isekai_bot.core.paths import AppPaths, ensure_directories, resolve_app_paths
from isekai_bot.ui.components.detection_overlay import DetectionOverlay
from isekai_bot.ui.components.recognition_panel import RecognitionPanel
from isekai_bot.ui.controllers.recognition_controller import RecognitionController
from isekai_bot.ui.theme.tokens import DARK_TOKENS
from isekai_bot.vision.calibration.calibration_service import CalibrationService
from isekai_bot.vision.recognition.color_analyzer import ColorAnalyzer
from isekai_bot.vision.recognition.decision_engine import DecisionEngine
from isekai_bot.vision.recognition.game_state_detector import GameStateDetector
from isekai_bot.vision.recognition.models import (
    BoundingBox,
    ElementRecognitionResult,
    GameScreenState,
    GameStateSnapshot,
    ProposedActionDecision,
    ProposedActionType,
    RecognitionStatus,
)
from isekai_bot.vision.recognition.recognition_service import RecognitionService


def _make_paths(root: Path) -> AppPaths:
    paths = resolve_app_paths(bootstrap_dir=root / "bootstrap", data_root=root / "data")
    ensure_directories(paths)
    return paths


def test_recognition_controller_monitoring_and_session_invalidation(tmp_path: Path) -> None:
    paths = _make_paths(tmp_path)
    ui_q: queue.Queue = queue.Queue()
    rec = RecognitionService(paths.calibration_templates_dir)
    ctrl = RecognitionController(
        recognition_service=rec,
        state_detector=GameStateDetector(rec, ColorAnalyzer()),
        decision_engine=DecisionEngine(),
        ui_queue=ui_q,
    )
    try:
        assert ctrl.is_monitoring is False
        ctrl.start_monitoring()
        assert ctrl.is_monitoring is True
        ctrl.invalidate_session("Desconectado")
        assert ctrl.is_monitoring is False
    finally:
        ctrl.shutdown()


def test_recognition_panel_and_overlay_render_snapshot(ctk_root: ctk.CTk, tmp_path: Path) -> None:
    paths = _make_paths(tmp_path)
    cal = CalibrationService(paths)
    ui_q: queue.Queue = queue.Queue()
    rec = RecognitionService(paths.calibration_templates_dir)
    ctrl = RecognitionController(
        recognition_service=rec,
        state_detector=GameStateDetector(rec, ColorAnalyzer()),
        decision_engine=DecisionEngine(),
        ui_queue=ui_q,
    )
    win = ctk.CTkToplevel(ctk_root)
    try:
        overlay = DetectionOverlay(win, DARK_TOKENS)
        panel = RecognitionPanel(
            win,
            tokens=DARK_TOKENS,
            controller=ctrl,
            calibration_service=cal,
            get_active_profile=lambda: None,
            get_connected_window=lambda: None,
            capture_live_bgr=lambda: None,
            get_session_id=lambda: "",
            on_toast=lambda _m, _l: None,
        )
        frame = np.zeros((120, 160, 3), dtype=np.uint8)
        snap = GameStateSnapshot(
            state=GameScreenState.FORGE_IDLE,
            reason="ok",
            session_id="s1",
            frame_id="f1",
            frame_width=160,
            frame_height=120,
            element_results={
                "forge.auto_button": ElementRecognitionResult(
                    element_id="forge.auto_button",
                    friendly_name="Botão Auto",
                    status=RecognitionStatus.DETECTED,
                    detected_box=BoundingBox(10, 10, 40, 20),
                    score=0.95,
                )
            },
        )
        decision = ProposedActionDecision(
            action=ProposedActionType.PROPOSE_OPEN_AUTO,
            reason="Forja em repouso",
            target_element_id="forge.auto_button",
            target_box=BoundingBox(10, 10, 40, 20),
        )
        overlay.set_result(frame, snap, decision)
        panel._on_analysis_completed(frame, snap, decision, "Teste")
        assert panel._decision_fields["action"]._value_label.cget("text") == "PROPOSE_OPEN_AUTO"
    finally:
        ctrl.shutdown()
        win.destroy()
