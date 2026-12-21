"""Unit tests for GuidedCalibrationWizard (R0.1.0-I) and OfflineReplayRunner (R0.1.0-K)."""

from __future__ import annotations

import numpy as np

from isekai_bot.vision.calibration.catalog import ElementCatalog
from isekai_bot.vision.calibration.guided_wizard import GuidedCalibrationWizard
from isekai_bot.vision.calibration.models import CalibrationProfile, ElementReference
from isekai_bot.vision.recognition.color_analyzer import ColorAnalyzer
from isekai_bot.vision.recognition.decision_engine import DecisionEngine
from isekai_bot.vision.recognition.game_state_detector import GameStateDetector
from isekai_bot.vision.recognition.models import GameScreenState
from isekai_bot.vision.recognition.recognition_service import RecognitionService
from isekai_bot.vision.recognition.replay_runner import OfflineReplayRunner


def test_guided_wizard_progresses_and_skips_calibrated_elements() -> None:
    cat = ElementCatalog()
    wizard = GuidedCalibrationWizard(cat)
    profile = CalibrationProfile(
        profile_id="p1", name="P1", description="", client_width=800, client_height=600
    )

    first = wizard.next_step(profile, feature_name="Abrir Auto")
    assert first is not None
    assert first.element_id == "forge.auto_button"
    assert "Auto" in first.display_name_pt

    profile.references["ref_1"] = ElementReference(
        reference_id="ref_1",
        profile_id="p1",
        element_id="forge.auto_button",
        friendly_name="Botão Auto",
        template_id="tpl1",
        roi_id="roi1",
        x=10,
        y=10,
        width=20,
        height=20,
        normalized_x=0.1,
        normalized_y=0.1,
        normalized_width=0.1,
        normalized_height=0.1,
        reference_width=800,
        reference_height=600,
        source_image_id="src1",
        source_kind="test",
        source_label="test",
        template_rel_path="p1/tpl1.png",
        template_sha256="abc",
    )
    nxt = wizard.next_step(profile, feature_name="Abrir Auto")
    assert nxt is not None
    assert nxt.element_id == "forge.auto_dialog"


def test_offline_replay_runner_evaluates_frames_without_side_effects(tmp_path) -> None:
    rec = RecognitionService(tmp_path)
    detector = GameStateDetector(rec, ColorAnalyzer())
    runner = OfflineReplayRunner(detector, DecisionEngine())
    profile = CalibrationProfile(
        profile_id="p1", name="P1", description="", client_width=800, client_height=600
    )

    frames = [
        ("frame_a.png", np.zeros((200, 200, 3), dtype=np.uint8)),
        ("frame_b.png", np.full((200, 200, 3), 255, dtype=np.uint8)),
    ]
    reports = runner.run_frames(
        frames,
        profile,
        expected_states=[GameScreenState.UNKNOWN, GameScreenState.UNKNOWN],
    )
    assert len(reports) == 2
    assert reports[0].source_label == "frame_a.png"
    assert reports[0].matched_expectation is (reports[0].detected_state == GameScreenState.UNKNOWN)
