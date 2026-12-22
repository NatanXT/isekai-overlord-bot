"""Analyzer for hammer quantity dropdown options and locked/blocked states."""

from __future__ import annotations

import re

import cv2
import numpy as np

from isekai_bot.vision.recognition.models import (
    BoundingBox,
    HammerOptionCandidate,
    OptionAvailability,
)

_QTY_RE = re.compile(r"(\d+)")


def parse_quantity_from_element_id(element_id: str) -> int | None:
    """Extract numeric quantity from custom element IDs like 'forge.hammer_option_20'."""
    m = _QTY_RE.search(element_id)
    return int(m.group(1)) if m else None


def _build_digit_templates() -> dict[str, np.ndarray]:
    """Build normalized 16x24 binary digit templates (0-9) using OpenCV Hershey fonts."""
    templates: dict[str, np.ndarray] = {}
    for d in "0123456789":
        canvas = np.zeros((32, 24), dtype=np.uint8)
        cv2.putText(canvas, d, (2, 26), cv2.FONT_HERSHEY_SIMPLEX, 0.9, 255, 2, cv2.LINE_AA)
        ys, xs = np.where(canvas > 64)
        if ys.size > 0 and xs.size > 0:
            crop = canvas[ys.min() : ys.max() + 1, xs.min() : xs.max() + 1]
            templates[d] = cv2.resize(crop, (16, 24), interpolation=cv2.INTER_AREA)
    return templates


_DIGIT_TEMPLATES: dict[str, np.ndarray] = _build_digit_templates()


class HammerDropdownAnalyzer:
    """Distinguishes AVAILABLE vs BLOCKED vs INCONCLUSIVE hammer options in a dropdown."""

    def __init__(
        self,
        min_unlocked_brightness: float = 105.0,
        blocked_brightness: float = 78.0,
        max_red_ratio: float = 0.08,
        min_text_std: float = 8.0,
    ) -> None:
        self._min_unlocked_brightness = min_unlocked_brightness
        self._blocked_brightness = blocked_brightness
        self._max_red_ratio = max_red_ratio
        self._min_text_std = min_text_std

    def classify_slot_availability_detailed(
        self, slot_bgr: np.ndarray
    ) -> tuple[OptionAvailability, float, str]:
        """Classify a single dropdown option crop as AVAILABLE, BLOCKED, or INCONCLUSIVE."""
        if slot_bgr is None or slot_bgr.size == 0:
            return (OptionAvailability.INCONCLUSIVE, 0.0, "Recorte de opção vazio.")

        hsv = cv2.cvtColor(slot_bgr, cv2.COLOR_BGR2HSV)
        gray = cv2.cvtColor(slot_bgr, cv2.COLOR_BGR2GRAY)
        mean_v = float(np.mean(hsv[:, :, 2]))
        gray_std = float(np.std(gray))
        total_px = float(slot_bgr.shape[0] * slot_bgr.shape[1])

        red_low = cv2.inRange(
            hsv, np.array([0, 70, 50], dtype=np.uint8), np.array([12, 255, 255], dtype=np.uint8)
        )
        red_high = cv2.inRange(
            hsv, np.array([168, 70, 50], dtype=np.uint8), np.array([179, 255, 255], dtype=np.uint8)
        )
        red_ratio = float(np.count_nonzero(cv2.bitwise_or(red_low, red_high))) / total_px

        if red_ratio >= self._max_red_ratio:
            return (
                OptionAvailability.BLOCKED,
                0.0,
                f"Opção bloqueada (indicador vermelho {red_ratio:.2f}).",
            )
        if mean_v < self._blocked_brightness:
            return (
                OptionAvailability.BLOCKED,
                0.0,
                f"Opção bloqueada/escurecida (brilho {mean_v:.1f}).",
            )
        if gray_std < self._min_text_std and mean_v < 150.0:
            return (
                OptionAvailability.INCONCLUSIVE,
                0.2,
                f"Contraste insuficiente na opção (std={gray_std:.1f}).",
            )
        if mean_v < self._min_unlocked_brightness:
            return (
                OptionAvailability.INCONCLUSIVE,
                0.4,
                f"Brilho ambíguo entre disponível e bloqueado (brilho {mean_v:.1f}).",
            )
        conf = min(0.95, 0.55 + (mean_v - self._min_unlocked_brightness) / 255.0)
        return (OptionAvailability.AVAILABLE, conf, f"Opção disponível (brilho {mean_v:.1f}).")

    def extract_quantity(
        self, crop_bgr: np.ndarray, min_score: float = 0.55
    ) -> tuple[int | None, float]:
        """Read an integer quantity locally from a BGR crop using OpenCV digit matching."""
        if crop_bgr is None or crop_bgr.size == 0 or not _DIGIT_TEMPLATES:
            return (None, 0.0)
        gray = cv2.cvtColor(crop_bgr, cv2.COLOR_BGR2GRAY)
        if gray.shape[0] < 8 or gray.shape[1] < 8:
            return (None, 0.0)
        scale = 2 if gray.shape[0] < 36 else 1
        if scale > 1:
            gray = cv2.resize(
                gray,
                (gray.shape[1] * scale, gray.shape[0] * scale),
                interpolation=cv2.INTER_CUBIC,
            )

        best_val: int | None = None
        best_conf = 0.0
        for invert in (False, True):
            src = 255 - gray if invert else gray
            _, binary = cv2.threshold(src, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
            contours, _ = cv2.findContours(binary, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            boxes: list[tuple[int, int, int, int]] = []
            h_img, w_img = binary.shape[:2]
            for cnt in contours:
                x, y, w, h = cv2.boundingRect(cnt)
                if h < max(8, int(h_img * 0.25)) or w < 3 or w > int(w_img * 0.8):
                    continue
                if h > int(h_img * 0.98) and w > int(w_img * 0.95):
                    continue
                boxes.append((x, y, w, h))
            if not boxes:
                continue
            if len(boxes) > 1:
                heights = sorted(b[3] for b in boxes)
                med_h = heights[len(heights) // 2]
                cys = sorted(b[1] + b[3] / 2.0 for b in boxes)
                med_cy = cys[len(cys) // 2]
                boxes = [
                    b
                    for b in boxes
                    if b[3] >= med_h * 0.55 and abs((b[1] + b[3] / 2.0) - med_cy) <= med_h * 0.5
                ]
                if not boxes:
                    continue
            boxes.sort(key=lambda b: b[0])
            digits: list[str] = []
            scores: list[float] = []
            partial_failure = False
            for x, y, w, h in boxes:
                glyph = cv2.resize(
                    binary[y : y + h, x : x + w], (16, 24), interpolation=cv2.INTER_AREA
                )
                top_d = ""
                top_s = -1.0
                for d, tmpl in _DIGIT_TEMPLATES.items():
                    res = cv2.matchTemplate(glyph, tmpl, cv2.TM_CCOEFF_NORMED)
                    score = float(res[0, 0])
                    if score > top_s:
                        top_s = score
                        top_d = d
                if top_s >= min_score and top_d:
                    digits.append(top_d)
                    scores.append(top_s)
                else:
                    # Never accept a partial number when any digit in the sequence fails
                    partial_failure = True
                    break
            if digits and not partial_failure:
                conf = sum(scores) / len(scores)
                try:
                    val = int("".join(digits))
                except ValueError:
                    continue
                if conf > best_conf:
                    best_conf = conf
                    best_val = val
        return (best_val, best_conf)

    def classify_slot_availability(self, slot_bgr: np.ndarray) -> tuple[bool, str]:
        """Backward-compatible boolean wrapper returning True only when AVAILABLE."""
        status, _conf, reason = self.classify_slot_availability_detailed(slot_bgr)
        return (status == OptionAvailability.AVAILABLE, reason)

    def analyze_region_slots(
        self,
        frame_bgr: np.ndarray,
        options_box: BoundingBox,
        slot_count_hint: int = 0,
    ) -> list[HammerOptionCandidate]:
        """Segment an open hammer dropdown region into candidate option boxes and classify each."""
        crop = frame_bgr[
            options_box.y : options_box.y + options_box.height,
            options_box.x : options_box.x + options_box.width,
        ]
        if crop.size == 0:
            return []

        gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
        edges = cv2.Canny(gray, 40, 120)
        kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (5, 3))
        closed = cv2.morphologyEx(edges, cv2.MORPH_CLOSE, kernel)
        contours, _ = cv2.findContours(closed, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

        candidates: list[HammerOptionCandidate] = []
        min_w = max(14, options_box.width // 6)
        min_h = max(10, options_box.height // 12)
        for cnt in contours:
            x, y, w, h = cv2.boundingRect(cnt)
            if w < min_w or h < min_h:
                continue
            if w > options_box.width * 0.96 and h > options_box.height * 0.92:
                continue
            slot_bgr = crop[y : y + h, x : x + w]
            status, conf, reason = self.classify_slot_availability_detailed(slot_bgr)
            qty, qty_conf = self.extract_quantity(slot_bgr)
            abs_box = BoundingBox(
                x=options_box.x + x,
                y=options_box.y + y,
                width=w,
                height=h,
            )
            candidates.append(
                HammerOptionCandidate(
                    label=f"{qty} martelos"
                    if qty is not None
                    else f"Opção ({abs_box.x},{abs_box.y})",
                    quantity=qty,
                    box=abs_box,
                    is_available=(status == OptionAvailability.AVAILABLE),
                    reason=reason,
                    availability=status,
                    confidence=min(conf, qty_conf) if qty is not None else conf,
                    availability_confidence=conf,
                    quantity_confidence=qty_conf,
                )
            )

        if not candidates and slot_count_hint > 1 and options_box.height >= slot_count_hint * 12:
            step_h = options_box.height // slot_count_hint
            for idx in range(slot_count_hint):
                sy = idx * step_h
                sh = step_h if idx < slot_count_hint - 1 else (options_box.height - sy)
                slot_bgr = crop[sy : sy + sh, :]
                status, conf, reason = self.classify_slot_availability_detailed(slot_bgr)
                qty, qty_conf = self.extract_quantity(slot_bgr)
                abs_box = BoundingBox(
                    x=options_box.x,
                    y=options_box.y + sy,
                    width=options_box.width,
                    height=sh,
                )
                candidates.append(
                    HammerOptionCandidate(
                        label=f"{qty} martelos" if qty is not None else f"Slot {idx + 1}",
                        quantity=qty,
                        box=abs_box,
                        is_available=(status == OptionAvailability.AVAILABLE),
                        reason=reason,
                        availability=status,
                        confidence=min(conf, qty_conf) if qty is not None else conf,
                        availability_confidence=conf,
                        quantity_confidence=qty_conf,
                    )
                )

        candidates.sort(key=lambda c: (c.box.y, c.box.x))
        return candidates
