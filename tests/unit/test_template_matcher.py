"""Unit tests for TemplateMatcher quality, variance, and ambiguity guards."""

from __future__ import annotations

import cv2
import numpy as np

from isekai_bot.vision.recognition.template_matcher import TemplateMatcher


def _textured_patch(seed: int, w: int = 40, h: int = 30) -> np.ndarray:
    rng = np.random.default_rng(seed)
    return rng.integers(30, 220, size=(h, w), dtype=np.uint8)


def test_template_matcher_detects_exact_pattern() -> None:
    matcher = TemplateMatcher()
    canvas = np.full((120, 160), 40, dtype=np.uint8)
    patch = _textured_patch(1, 40, 30)
    canvas[45:75, 60:100] = patch

    outcome = matcher.match_gray(canvas, patch, threshold=0.85)
    assert outcome.valid is True
    assert outcome.score >= 0.99
    assert outcome.local_box is not None
    assert (outcome.local_box.x, outcome.local_box.y) == (60, 45)


def test_template_matcher_rejects_low_variance_template() -> None:
    matcher = TemplateMatcher(min_template_std=2.0)
    canvas = np.full((100, 100), 120, dtype=np.uint8)
    flat = np.full((20, 20), 120, dtype=np.uint8)

    outcome = matcher.match_gray(canvas, flat, threshold=0.80)
    assert outcome.valid is False
    assert "variância" in outcome.reason.lower()


def test_template_matcher_rejects_oversized_template() -> None:
    matcher = TemplateMatcher()
    canvas = _textured_patch(2, 30, 30)
    tpl = _textured_patch(3, 50, 20)

    outcome = matcher.match_gray(canvas, tpl, threshold=0.80)
    assert outcome.valid is False
    assert "maior" in outcome.reason.lower()


def test_template_matcher_flags_ambiguous_duplicate_peaks() -> None:
    matcher = TemplateMatcher(ambiguity_margin=0.05)
    canvas = np.full((120, 200), 20, dtype=np.uint8)
    patch = _textured_patch(4, 32, 24)
    canvas[20:44, 20:52] = patch
    canvas[60:84, 120:152] = patch  # identical second candidate

    outcome = matcher.match_gray(canvas, patch, threshold=0.85)
    assert outcome.valid is True
    assert outcome.second_best_score is not None
    assert outcome.second_best_score >= 0.99
    assert "ambígua" in outcome.reason.lower()
    _ = cv2
