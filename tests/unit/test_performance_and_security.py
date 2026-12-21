"""Performance stability (R0.1.0-Q) and negative security tests (R0.1.0-S)."""

from __future__ import annotations

import time
from pathlib import Path

import numpy as np
import pytest

from isekai_bot.automation.models import AutomationActionType, ExecutionMode
from isekai_bot.core.exceptions import SafetyGuardError
from isekai_bot.safety.automation_guard import AutomationAuthorization, AutomationGuard
from isekai_bot.safety.emergency_stop import EmergencyStopController
from isekai_bot.vision.calibration.models import CalibrationProfile
from isekai_bot.vision.recognition.color_analyzer import ColorAnalyzer
from isekai_bot.vision.recognition.game_state_detector import GameStateDetector
from isekai_bot.vision.recognition.hammer_analyzer import HammerDropdownAnalyzer
from isekai_bot.vision.recognition.models import (
    BoundingBox,
    HammerOptionCandidate,
    OptionAvailability,
)
from isekai_bot.vision.recognition.recognition_service import RecognitionService


def test_prolonged_offline_recognition_loop_stays_fast_and_bounded(tmp_path: Path) -> None:
    rec = RecognitionService(tmp_path)
    detector = GameStateDetector(rec, ColorAnalyzer())
    profile = CalibrationProfile(
        profile_id="p1", name="P1", description="", client_width=320, client_height=240
    )
    frame = np.zeros((240, 320, 3), dtype=np.uint8)

    t0 = time.monotonic()
    for idx in range(50):
        snap = detector.detect_state(frame, profile, session_id="s1", frame_id=f"f_{idx}")
        assert snap.frame_id == f"f_{idx}"
    elapsed = time.monotonic() - t0
    assert elapsed < 3.0


def test_f8_hotkey_cannot_be_bypassed_on_real_backend() -> None:
    estop = EmergencyStopController()
    guard = AutomationGuard(estop)
    auth = AutomationAuthorization(
        mode=ExecutionMode.SINGLE_FORGE_RUN,
        real_execution_authorized=True,
        terms_confirmed=True,
        authorized_profile_id="p1",
        authorized_session_id="s1",
        authorized_hwnd=1,
        authorized_pid=2,
        require_hotkey=False,  # Attempted bypass must fail when is_real_backend=True
    )
    with pytest.raises(SafetyGuardError, match="F8"):
        guard.assert_action_authorized(
            AutomationActionType.OPEN_AUTO,
            auth,
            is_paused=False,
            is_real_backend=True,
        )


def test_hammer_inconclusive_slot_distinguished_from_available() -> None:
    analyzer = HammerDropdownAnalyzer()
    ambiguous = np.full((24, 60, 3), (90, 90, 90), dtype=np.uint8)
    status, _conf, reason = analyzer.classify_slot_availability_detailed(ambiguous)
    assert status == OptionAvailability.INCONCLUSIVE
    cand = HammerOptionCandidate(
        label="forge.hammer_option_x",
        quantity=None,
        box=BoundingBox(0, 0, 60, 24),
        is_available=False,
        reason=reason,
        availability=status,
        confidence=0.2,
    )
    assert cand.is_available is False
