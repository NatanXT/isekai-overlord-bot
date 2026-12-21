"""HSV color + shape + template evidence analyzer for comparison arrow indicators."""

from __future__ import annotations

import time

import cv2
import numpy as np

from isekai_bot.vision.recognition.models import (
    ArrowClassification,
    BoundingBox,
    IndicatorAnalysisResult,
    RecognitionStatus,
)


class ColorAnalyzer:
    """Distinguishes green-up (UPGRADE) vs red-down (DOWNGRADE) indicators fail-closed."""

    def __init__(self, min_color_ratio: float = 0.02, dominance_factor: float = 1.6) -> None:
        self._min_color_ratio = min_color_ratio
        self._dominance_factor = dominance_factor

    @staticmethod
    def _estimate_vertical_direction(mask: np.ndarray) -> str:
        """Estimate whether a binary arrow mask tapers toward the top ('up') or bottom ('down')."""
        ys, xs = np.where(mask > 0)
        if len(ys) < 12:
            return "neutral"
        y_min, y_max = int(ys.min()), int(ys.max())
        height = y_max - y_min + 1
        if height < 4:
            return "neutral"
        mid = y_min + height // 2
        top_widths: list[int] = []
        bot_widths: list[int] = []
        for y in range(y_min, y_max + 1):
            row_xs = xs[ys == y]
            if len(row_xs) == 0:
                continue
            span = int(row_xs.max() - row_xs.min() + 1)
            if y < mid:
                top_widths.append(span)
            elif y > mid:
                bot_widths.append(span)
        if not top_widths or not bot_widths:
            return "neutral"
        avg_top = sum(top_widths) / len(top_widths)
        avg_bot = sum(bot_widths) / len(bot_widths)
        if avg_top < avg_bot * 0.85:
            return "up"
        if avg_bot < avg_top * 0.85:
            return "down"
        return "neutral"

    def analyze_indicator(
        self,
        roi_bgr: np.ndarray | None,
        region_used: BoundingBox | None = None,
        up_score: float = 0.0,
        down_score: float = 0.0,
        comparison_context_active: bool = True,
        up_status: RecognitionStatus | None = None,
        down_status: RecognitionStatus | None = None,
    ) -> IndicatorAnalysisResult:
        t0 = time.perf_counter()
        eff_up_score = up_score if up_status in (None, RecognitionStatus.DETECTED) else 0.0
        eff_down_score = down_score if down_status in (None, RecognitionStatus.DETECTED) else 0.0

        if not comparison_context_active:
            return IndicatorAnalysisResult(
                classification=ArrowClassification.NOT_AVAILABLE,
                green_ratio=0.0,
                red_ratio=0.0,
                up_score=eff_up_score,
                down_score=eff_down_score,
                reason="Janela de comparação não está ativa no frame atual.",
                region_used=region_used,
                duration_ms=(time.perf_counter() - t0) * 1000.0,
            )

        if roi_bgr is None or roi_bgr.size == 0:
            return IndicatorAnalysisResult(
                classification=ArrowClassification.NOT_AVAILABLE,
                green_ratio=0.0,
                red_ratio=0.0,
                up_score=eff_up_score,
                down_score=eff_down_score,
                reason="Região do indicador ausente ou vazia.",
                region_used=region_used,
                duration_ms=(time.perf_counter() - t0) * 1000.0,
            )

        up_tpl_detected = up_status == RecognitionStatus.DETECTED
        down_tpl_detected = down_status == RecognitionStatus.DETECTED
        if up_tpl_detected and down_tpl_detected:
            return IndicatorAnalysisResult(
                classification=ArrowClassification.AMBIGUOUS,
                green_ratio=0.0,
                red_ratio=0.0,
                up_score=eff_up_score,
                down_score=eff_down_score,
                reason="Templates de seta superior e inferior detectados simultaneamente.",
                region_used=region_used,
                duration_ms=(time.perf_counter() - t0) * 1000.0,
            )

        hsv = cv2.cvtColor(roi_bgr, cv2.COLOR_BGR2HSV)
        total_px = float(roi_bgr.shape[0] * roi_bgr.shape[1])

        green_mask = cv2.inRange(
            hsv,
            np.array([35, 60, 50], dtype=np.uint8),
            np.array([90, 255, 255], dtype=np.uint8),
        )
        red_low = cv2.inRange(
            hsv,
            np.array([0, 60, 50], dtype=np.uint8),
            np.array([12, 255, 255], dtype=np.uint8),
        )
        red_high = cv2.inRange(
            hsv,
            np.array([168, 60, 50], dtype=np.uint8),
            np.array([179, 255, 255], dtype=np.uint8),
        )
        red_mask = cv2.bitwise_or(red_low, red_high)

        green_ratio = float(np.count_nonzero(green_mask)) / total_px
        red_ratio = float(np.count_nonzero(red_mask)) / total_px

        green_present = green_ratio >= self._min_color_ratio
        red_present = red_ratio >= self._min_color_ratio

        if green_present and red_present:
            ratio_hi = max(green_ratio, red_ratio)
            ratio_lo = min(green_ratio, red_ratio)
            if ratio_hi < ratio_lo * self._dominance_factor:
                return IndicatorAnalysisResult(
                    classification=ArrowClassification.AMBIGUOUS,
                    green_ratio=green_ratio,
                    red_ratio=red_ratio,
                    up_score=eff_up_score,
                    down_score=eff_down_score,
                    reason=(
                        f"Presença simultânea de verde ({green_ratio:.3f}) "
                        f"e vermelho ({red_ratio:.3f})."
                    ),
                    region_used=region_used,
                    duration_ms=(time.perf_counter() - t0) * 1000.0,
                )

        if not green_present and not red_present:
            return IndicatorAnalysisResult(
                classification=ArrowClassification.UNKNOWN,
                green_ratio=green_ratio,
                red_ratio=red_ratio,
                up_score=eff_up_score,
                down_score=eff_down_score,
                reason="Nenhuma cor indicativa dominante (verde/vermelho) detectada.",
                region_used=region_used,
                duration_ms=(time.perf_counter() - t0) * 1000.0,
            )

        if green_present and green_ratio >= red_ratio * self._dominance_factor:
            shape = self._estimate_vertical_direction(green_mask)
            if shape == "down" or down_tpl_detected:
                return IndicatorAnalysisResult(
                    classification=ArrowClassification.AMBIGUOUS,
                    green_ratio=green_ratio,
                    red_ratio=red_ratio,
                    up_score=eff_up_score,
                    down_score=eff_down_score,
                    reason="Conflito entre cor verde e forma/template descendente.",
                    region_used=region_used,
                    duration_ms=(time.perf_counter() - t0) * 1000.0,
                )
            if shape != "up" and not up_tpl_detected:
                return IndicatorAnalysisResult(
                    classification=ArrowClassification.UNKNOWN,
                    green_ratio=green_ratio,
                    red_ratio=red_ratio,
                    up_score=eff_up_score,
                    down_score=eff_down_score,
                    reason=(
                        f"Região verde ({green_ratio:.3f}) sem formato ou template "
                        "de seta ascendente confirmado."
                    ),
                    region_used=region_used,
                    duration_ms=(time.perf_counter() - t0) * 1000.0,
                )
            return IndicatorAnalysisResult(
                classification=ArrowClassification.UPGRADE,
                green_ratio=green_ratio,
                red_ratio=red_ratio,
                up_score=eff_up_score,
                down_score=eff_down_score,
                reason=f"Seta verde ascendente confirmada ({green_ratio:.3f}, forma={shape}, tpl={up_tpl_detected}).",
                region_used=region_used,
                duration_ms=(time.perf_counter() - t0) * 1000.0,
            )

        if red_present and red_ratio >= green_ratio * self._dominance_factor:
            shape = self._estimate_vertical_direction(red_mask)
            if shape == "up" or up_tpl_detected:
                return IndicatorAnalysisResult(
                    classification=ArrowClassification.AMBIGUOUS,
                    green_ratio=green_ratio,
                    red_ratio=red_ratio,
                    up_score=eff_up_score,
                    down_score=eff_down_score,
                    reason="Conflito entre cor vermelha e forma/template ascendente.",
                    region_used=region_used,
                    duration_ms=(time.perf_counter() - t0) * 1000.0,
                )
            if shape != "down" and not down_tpl_detected:
                return IndicatorAnalysisResult(
                    classification=ArrowClassification.UNKNOWN,
                    green_ratio=green_ratio,
                    red_ratio=red_ratio,
                    up_score=eff_up_score,
                    down_score=eff_down_score,
                    reason=(
                        f"Região vermelha ({red_ratio:.3f}) sem formato ou template "
                        "de seta descendente confirmado."
                    ),
                    region_used=region_used,
                    duration_ms=(time.perf_counter() - t0) * 1000.0,
                )
            return IndicatorAnalysisResult(
                classification=ArrowClassification.DOWNGRADE,
                green_ratio=green_ratio,
                red_ratio=red_ratio,
                up_score=eff_up_score,
                down_score=eff_down_score,
                reason=f"Seta vermelha descendente confirmada ({red_ratio:.3f}, forma={shape}, tpl={down_tpl_detected}).",
                region_used=region_used,
                duration_ms=(time.perf_counter() - t0) * 1000.0,
            )

        return IndicatorAnalysisResult(
            classification=ArrowClassification.AMBIGUOUS,
            green_ratio=green_ratio,
            red_ratio=red_ratio,
            up_score=eff_up_score,
            down_score=eff_down_score,
            reason="Evidência insuficiente para distinguir seta superior/inferior.",
            region_used=region_used,
            duration_ms=(time.perf_counter() - t0) * 1000.0,
        )
