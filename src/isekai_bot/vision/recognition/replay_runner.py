"""Offline visual replay and scenario simulator (R0.1.0-K, zero real input)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np

from isekai_bot.vision.calibration.calibration_service import CalibrationService
from isekai_bot.vision.calibration.models import CalibrationProfile
from isekai_bot.vision.recognition.decision_engine import DecisionEngine
from isekai_bot.vision.recognition.game_state_detector import GameStateDetector
from isekai_bot.vision.recognition.models import (
    GameScreenState,
    ProposedActionType,
)


@dataclass(frozen=True, slots=True)
class ReplayStepReport:
    """Offline evaluation result for a single frame in a replay sequence."""

    index: int
    source_label: str
    detected_state: GameScreenState
    proposed_action: ProposedActionType
    target_element_id: str | None
    is_compatible: bool
    duration_ms: float
    expected_state: GameScreenState | None = None
    matched_expectation: bool | None = None
    reason: str = ""


class OfflineReplayRunner:
    """Evaluates ordered image sequences strictly offline (never authorizes real clicks)."""

    def __init__(
        self,
        detector: GameStateDetector,
        decision_engine: DecisionEngine | None = None,
    ) -> None:
        self._detector = detector
        self._decision = decision_engine or DecisionEngine()

    def run_frames(
        self,
        frames: list[tuple[str, np.ndarray]],
        profile: CalibrationProfile,
        desired_rarity_id: str | None = None,
        expected_states: list[GameScreenState | None] | None = None,
    ) -> list[ReplayStepReport]:
        reports: list[ReplayStepReport] = []
        for idx, (label, bgr) in enumerate(frames):
            snap = self._detector.detect_state(
                frame_bgr=bgr,
                profile=profile,
                session_id="replay_offline",
                frame_id=f"rep_{idx:04d}",
                window=None,
                selected_rarity_element_id=desired_rarity_id,
                is_offline=True,
            )
            decision = self._decision.decide(
                snapshot=snap,
                selected_rarity_element_id=desired_rarity_id,
            )
            exp = expected_states[idx] if expected_states and idx < len(expected_states) else None
            matched = (snap.state == exp) if exp is not None else None
            reports.append(
                ReplayStepReport(
                    index=idx,
                    source_label=label,
                    detected_state=snap.state,
                    proposed_action=decision.action,
                    target_element_id=decision.target_element_id,
                    is_compatible=snap.is_compatible,
                    duration_ms=snap.duration_ms,
                    expected_state=exp,
                    matched_expectation=matched,
                    reason=decision.reason,
                )
            )
        return reports

    def run_image_paths(
        self,
        paths: list[Path],
        profile: CalibrationProfile,
        desired_rarity_id: str | None = None,
        expected_states: list[GameScreenState | None] | None = None,
    ) -> list[ReplayStepReport]:
        frames: list[tuple[str, np.ndarray]] = []
        for p in paths:
            bgr = CalibrationService.load_reference_image(p)
            frames.append((p.name, bgr))
        return self.run_frames(
            frames=frames,
            profile=profile,
            desired_rarity_id=desired_rarity_id,
            expected_states=expected_states,
        )
