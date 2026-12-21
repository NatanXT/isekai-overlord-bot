"""Unit tests for ColorAnalyzer arrow indicator classification."""

from __future__ import annotations

import cv2
import numpy as np

from isekai_bot.vision.recognition.color_analyzer import ColorAnalyzer
from isekai_bot.vision.recognition.models import ArrowClassification, RecognitionStatus


def _draw_triangle_bgr(up: bool, bgr_color: tuple[int, int, int]) -> np.ndarray:
    img = np.full((48, 48, 3), 30, dtype=np.uint8)
    if up:
        pts = np.array([[24, 6], [8, 40], [40, 40]], dtype=np.int32)
    else:
        pts = np.array([[8, 8], [40, 8], [24, 42]], dtype=np.int32)
    cv2.fillPoly(img, [pts], bgr_color)
    return img


def test_color_analyzer_detects_green_upgrade() -> None:
    analyzer = ColorAnalyzer()
    img = _draw_triangle_bgr(up=True, bgr_color=(40, 220, 40))
    res = analyzer.analyze_indicator(
        img, up_score=0.90, down_score=0.20, comparison_context_active=True
    )
    assert res.classification == ArrowClassification.UPGRADE
    assert res.green_ratio > 0.10


def test_color_analyzer_detects_red_downgrade() -> None:
    analyzer = ColorAnalyzer()
    img = _draw_triangle_bgr(up=False, bgr_color=(30, 30, 230))
    res = analyzer.analyze_indicator(
        img, up_score=0.15, down_score=0.92, comparison_context_active=True
    )
    assert res.classification == ArrowClassification.DOWNGRADE
    assert res.red_ratio > 0.10


def test_color_analyzer_flags_mixed_colors_as_ambiguous() -> None:
    analyzer = ColorAnalyzer()
    img = np.full((48, 48, 3), 30, dtype=np.uint8)
    img[:, :24] = (40, 220, 40)
    img[:, 24:] = (30, 30, 230)
    res = analyzer.analyze_indicator(img, comparison_context_active=True)
    assert res.classification == ArrowClassification.AMBIGUOUS


def test_color_analyzer_returns_unknown_on_neutral_gray() -> None:
    analyzer = ColorAnalyzer()
    img = np.full((48, 48, 3), 120, dtype=np.uint8)
    res = analyzer.analyze_indicator(img, comparison_context_active=True)
    assert res.classification == ArrowClassification.UNKNOWN


def test_color_analyzer_returns_not_available_outside_comparison() -> None:
    analyzer = ColorAnalyzer()
    img = _draw_triangle_bgr(up=True, bgr_color=(40, 220, 40))
    res = analyzer.analyze_indicator(img, comparison_context_active=False)
    assert res.classification == ArrowClassification.NOT_AVAILABLE


def test_color_analyzer_flags_color_vs_template_conflict_as_ambiguous() -> None:
    analyzer = ColorAnalyzer()
    img = _draw_triangle_bgr(up=True, bgr_color=(40, 220, 40))
    res = analyzer.analyze_indicator(
        img,
        up_score=0.20,
        down_score=0.88,
        comparison_context_active=True,
        up_status=RecognitionStatus.NOT_DETECTED,
        down_status=RecognitionStatus.DETECTED,
    )
    assert res.classification == ArrowClassification.AMBIGUOUS


def test_color_analyzer_rejects_solid_rectangles_and_blobs_without_arrow() -> None:
    analyzer = ColorAnalyzer()
    solid_red = np.full((48, 48, 3), (30, 30, 230), dtype=np.uint8)
    solid_green = np.full((48, 48, 3), (40, 220, 40), dtype=np.uint8)

    blob_red = np.full((48, 48, 3), 30, dtype=np.uint8)
    cv2.circle(blob_red, (24, 24), 12, (30, 30, 230), -1)

    blob_green = np.full((48, 48, 3), 30, dtype=np.uint8)
    cv2.circle(blob_green, (24, 24), 12, (40, 220, 40), -1)

    for sample in (solid_red, solid_green, blob_red, blob_green):
        res = analyzer.analyze_indicator(
            sample,
            up_score=0.95,
            down_score=0.95,
            comparison_context_active=True,
            up_status=RecognitionStatus.INVALID_REFERENCE,
            down_status=RecognitionStatus.NOT_DETECTED,
        )
        assert res.classification == ArrowClassification.UNKNOWN


def test_color_analyzer_flags_two_competing_detected_arrows_as_ambiguous() -> None:
    analyzer = ColorAnalyzer()
    img = _draw_triangle_bgr(up=True, bgr_color=(40, 220, 40))
    res = analyzer.analyze_indicator(
        img,
        up_score=0.90,
        down_score=0.90,
        comparison_context_active=True,
        up_status=RecognitionStatus.DETECTED,
        down_status=RecognitionStatus.DETECTED,
    )
    assert res.classification == ArrowClassification.AMBIGUOUS
