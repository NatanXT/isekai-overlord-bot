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
