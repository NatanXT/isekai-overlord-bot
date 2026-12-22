"""OpenCV template matching with quality, variance, and ambiguity guards."""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

from isekai_bot.vision.recognition.models import BoundingBox


@dataclass(frozen=True, slots=True)
class RawMatchOutcome:
    """Internal match outcome for a single template against a search crop."""

    valid: bool
    score: float
    second_best_score: float | None
    local_box: BoundingBox | None
    reason: str


class TemplateMatcher:
    """Executes TM_CCOEFF_NORMED matching with variance, bounds, and peak-separation checks."""

    def __init__(
        self,
        min_template_std: float = 2.0,
        ambiguity_margin: float = 0.05,
    ) -> None:
        self._min_template_std = min_template_std
        self._ambiguity_margin = ambiguity_margin

    def match_gray(
        self,
        search_gray: np.ndarray,
        template_gray: np.ndarray,
        threshold: float,
    ) -> RawMatchOutcome:
        if search_gray.size == 0 or template_gray.size == 0:
            return RawMatchOutcome(
                valid=False,
                score=0.0,
                second_best_score=None,
                local_box=None,
                reason="Imagem ou template vazio.",
            )

        sh, sw = search_gray.shape[:2]
        th, tw = template_gray.shape[:2]
        if th > sh or tw > sw:
            return RawMatchOutcome(
                valid=False,
                score=0.0,
                second_best_score=None,
                local_box=None,
                reason=f"Template ({tw}x{th}) maior que a região de busca ({sw}x{sh}).",
            )

        if float(np.std(template_gray)) < self._min_template_std:
            return RawMatchOutcome(
                valid=False,
                score=0.0,
                second_best_score=None,
                local_box=None,
                reason="Template de baixa variância (região uniforme), rejeitado para evitar falso positivo.",
            )

        result_map = cv2.matchTemplate(search_gray, template_gray, cv2.TM_CCOEFF_NORMED)
        return self._evaluate_result_map(result_map, tw, th, threshold)

    def match_gray_multiscale(
        self,
        search_gray: np.ndarray,
        template_gray: np.ndarray,
        threshold: float,
        scales: tuple[float, ...] = (0.95, 1.05),
    ) -> RawMatchOutcome:
        """Run bounded multiscale matching after scale 1.0 fails, within [0.90, 1.10]."""
        base = self.match_gray(search_gray, template_gray, threshold)
        if not base.valid or (base.local_box is not None and base.score >= threshold):
            return base

        sh, sw = search_gray.shape[:2]
        th, tw = template_gray.shape[:2]
        best_outcome = base
        for scale in scales:
            if scale < 0.90 or scale > 1.10 or abs(scale - 1.0) < 1e-3:
                continue
            ntw = max(4, int(round(tw * scale)))
            nth = max(4, int(round(th * scale)))
            if ntw > sw or nth > sh:
                continue
            interp = cv2.INTER_AREA if scale < 1.0 else cv2.INTER_CUBIC
            scaled_tmpl = cv2.resize(template_gray, (ntw, nth), interpolation=interp)
            outcome = self.match_gray(search_gray, scaled_tmpl, threshold)
            if outcome.valid and outcome.score > best_outcome.score:
                best_outcome = outcome
            if (
                outcome.valid
                and outcome.local_box is not None
                and outcome.score >= threshold
                and "ambígua" not in outcome.reason.lower()
            ):
                return outcome
        return best_outcome

    def match_gray_border_masked(
        self,
        search_gray: np.ndarray,
        template_gray: np.ndarray,
        threshold: float,
        border_fraction: float = 0.22,
        right_arrow_fraction: float = 0.26,
    ) -> RawMatchOutcome:
        """Match template using only stable borders and right dropdown arrow, masking variable interior."""
        if search_gray.size == 0 or template_gray.size == 0:
            return RawMatchOutcome(False, 0.0, None, None, "Imagem ou template vazio.")
        sh, sw = search_gray.shape[:2]
        th, tw = template_gray.shape[:2]
        if th > sh or tw > sw:
            return RawMatchOutcome(
                False,
                0.0,
                None,
                None,
                f"Template ({tw}x{th}) maior que a região de busca ({sw}x{sh}).",
            )
        if th < 12 or tw < 20:
            return self.match_gray(search_gray, template_gray, threshold)

        bw = max(3, int(round(tw * border_fraction * 0.5)))
        bh = max(3, int(round(th * border_fraction)))
        rw = max(bw, int(round(tw * right_arrow_fraction)))
        mask = np.full((th, tw), 255, dtype=np.uint8)
        ix0, ix1 = bw, max(bw + 1, tw - rw)
        iy0, iy1 = bh, max(bh + 1, th - bh)
        mask[iy0:iy1, ix0:ix1] = 0

        border_pixels = template_gray[mask > 0]
        if border_pixels.size < 16 or float(np.std(border_pixels)) < self._min_template_std:
            return RawMatchOutcome(
                False,
                0.0,
                None,
                None,
                "Bordas do template sem variância suficiente para máscara estrutural.",
            )

        result_map = cv2.matchTemplate(search_gray, template_gray, cv2.TM_CCOEFF_NORMED, mask=mask)
        return self._evaluate_result_map(result_map, tw, th, threshold)

    def _evaluate_result_map(
        self,
        result_map: np.ndarray,
        tw: int,
        th: int,
        threshold: float,
    ) -> RawMatchOutcome:
        if not np.all(np.isfinite(result_map)):
            return RawMatchOutcome(
                valid=False,
                score=0.0,
                second_best_score=None,
                local_box=None,
                reason="Mapa de correspondência contém valores não finitos (NaN/Inf).",
            )

        _, max_val, _, max_loc = cv2.minMaxLoc(result_map)
        best_score = float(max_val)
        best_x, best_y = int(max_loc[0]), int(max_loc[1])

        second_best: float | None = None
        if result_map.shape[0] > 1 or result_map.shape[1] > 1:
            suppressed = result_map.copy()
            rx = max(2, tw // 2)
            ry = max(2, th // 2)
            x0 = max(0, best_x - rx)
            y0 = max(0, best_y - ry)
            x1 = min(suppressed.shape[1], best_x + rx + 1)
            y1 = min(suppressed.shape[0], best_y + ry + 1)
            suppressed[y0:y1, x0:x1] = -1.0
            _, sec_val, _, _ = cv2.minMaxLoc(suppressed)
            if np.isfinite(sec_val) and sec_val > -1.0:
                second_best = float(sec_val)

        if best_score < threshold:
            return RawMatchOutcome(
                valid=True,
                score=best_score,
                second_best_score=second_best,
                local_box=None,
                reason=f"Pontuação {best_score:.3f} abaixo do limiar {threshold:.3f}.",
            )

        if (
            second_best is not None
            and second_best >= threshold * 0.92
            and (best_score - second_best) < self._ambiguity_margin
        ):
            return RawMatchOutcome(
                valid=True,
                score=best_score,
                second_best_score=second_best,
                local_box=BoundingBox(x=best_x, y=best_y, width=tw, height=th),
                reason=(
                    f"Detecção ambígua: melhor={best_score:.3f}, "
                    f"concorrente={second_best:.3f} (margem < {self._ambiguity_margin:.2f})."
                ),
            )

        return RawMatchOutcome(
            valid=True,
            score=best_score,
            second_best_score=second_best,
            local_box=BoundingBox(x=best_x, y=best_y, width=tw, height=th),
            reason=f"Correspondência aceita ({best_score:.3f} >= {threshold:.3f}).",
        )
