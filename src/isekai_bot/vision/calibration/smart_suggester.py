"""Smart calibration ROI suggester for full-screen captures (R0.1.0-Z.5)."""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

from isekai_bot.vision.recognition.hammer_analyzer import HammerDropdownAnalyzer


@dataclass(frozen=True, slots=True)
class CalibrationSuggestion:
    """Candidate ROI suggested from a full capture (requires explicit user approval)."""

    element_id: str
    display_name_pt: str
    context_name: str
    x: int
    y: int
    width: int
    height: int
    confidence: float
    notes_pt: str


class SmartCalibrationSuggester:
    """Detects candidate UI regions from a single capture without auto-saving them."""

    def __init__(self) -> None:
        self._hammer_analyzer = HammerDropdownAnalyzer()

    def suggest_for_context(
        self,
        frame_bgr: np.ndarray,
        context_name: str,
    ) -> list[CalibrationSuggestion]:
        if frame_bgr is None or frame_bgr.size == 0:
            return []
        h, w = frame_bgr.shape[:2]
        gray = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2GRAY)
        edges = cv2.Canny(gray, 45, 140)
        kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (7, 5))
        closed = cv2.morphologyEx(edges, cv2.MORPH_CLOSE, kernel)
        contours, _ = cv2.findContours(closed, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)

        boxes: list[tuple[int, int, int, int]] = []
        for cnt in contours:
            bx, by, bw, bh = cv2.boundingRect(cnt)
            if bw < max(24, w // 35) or bh < max(16, h // 45):
                continue
            if bw > int(w * 0.92) and bh > int(h * 0.92):
                continue
            boxes.append((bx, by, bw, bh))
        boxes.sort(key=lambda b: (b[1], b[0]))
        if not boxes:
            return []

        suggestions: list[CalibrationSuggestion] = []
        if context_name == "Menu Auto":
            largest = max(boxes, key=lambda b: b[2] * b[3])
            lx, ly, lw, lh = largest
            suggestions.append(
                CalibrationSuggestion(
                    "forge.auto_dialog",
                    "Janela Auto",
                    context_name,
                    lx,
                    ly,
                    lw,
                    min(lh, max(36, lh // 5)),
                    0.75,
                    "Cabeçalho/moldura principal sugerida.",
                )
            )
            inner = [
                b
                for b in boxes
                if b != largest and b[0] >= lx and b[1] >= ly and (b[0] + b[2]) <= (lx + lw)
            ]
            if inner:
                bottom_btn = max(inner, key=lambda b: b[1])
                suggestions.append(
                    CalibrationSuggestion(
                        "forge.start_button",
                        "Botão Iniciar",
                        context_name,
                        *bottom_btn,
                        0.7,
                        "Botão inferior sugerido dentro do menu.",
                    )
                )
                mid = [b for b in inner if b != bottom_btn and b[2] >= 60]
                if mid:
                    suggestions.append(
                        CalibrationSuggestion(
                            "forge.rarity_selector",
                            "Seletor de raridade",
                            context_name,
                            *mid[0],
                            0.65,
                            "Primeiro controle seletor sugerido.",
                        )
                    )
                if len(mid) > 1:
                    suggestions.append(
                        CalibrationSuggestion(
                            "forge.hammer_selector",
                            "Seletor de martelos",
                            context_name,
                            *mid[1],
                            0.65,
                            "Segundo controle seletor sugerido.",
                        )
                    )
        elif context_name == "Lista de raridades":
            tall = max(boxes, key=lambda b: b[3])
            suggestions.append(
                CalibrationSuggestion(
                    "forge.rarity_options_region",
                    "Lista de raridades",
                    context_name,
                    *tall,
                    0.72,
                    "Caixa vertical de opções sugerida.",
                )
            )
        elif context_name == "Lista de martelos":
            tall = max(boxes, key=lambda b: b[3])
            suggestions.append(
                CalibrationSuggestion(
                    "forge.hammer_options_region",
                    "Lista de martelos",
                    context_name,
                    *tall,
                    0.72,
                    "Caixa vertical de quantidades sugerida.",
                )
            )
            from isekai_bot.vision.recognition.models import BoundingBox

            opts = self._hammer_analyzer.analyze_region_slots(
                frame_bgr, BoundingBox(tall[0], tall[1], tall[2], tall[3])
            )
            for opt in opts[:5]:
                if opt.quantity is not None:
                    suggestions.append(
                        CalibrationSuggestion(
                            f"forge.hammer_option_{opt.quantity}",
                            f"Opção {opt.quantity} martelos",
                            context_name,
                            opt.box.x,
                            opt.box.y,
                            opt.box.width,
                            opt.box.height,
                            opt.confidence,
                            opt.reason,
                        )
                    )
        elif context_name == "Comparação de equipamentos":
            hsv = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2HSV)
            green = cv2.inRange(
                hsv,
                np.array([35, 60, 60], dtype=np.uint8),
                np.array([90, 255, 255], dtype=np.uint8),
            )
            red1 = cv2.inRange(
                hsv, np.array([0, 70, 60], dtype=np.uint8), np.array([12, 255, 255], dtype=np.uint8)
            )
            mask = cv2.bitwise_or(green, red1)
            ys, xs = np.where(mask > 0)
            if ys.size > 0 and xs.size > 0:
                ix = max(0, int(xs.min()) - 4)
                iy = max(0, int(ys.min()) - 4)
                iw = min(w - ix, int(xs.max() - xs.min()) + 8)
                ih = min(h - iy, int(ys.max() - ys.min()) + 8)
                suggestions.append(
                    CalibrationSuggestion(
                        "equipment.comparison_indicator_region",
                        "Região da seta",
                        context_name,
                        ix,
                        iy,
                        iw,
                        ih,
                        0.7,
                        "Região colorida de indicador sugerida.",
                    )
                )
            bottom_btns = [b for b in boxes if b[1] > h // 2]
            bottom_btns.sort(key=lambda b: b[0])
            if bottom_btns:
                suggestions.append(
                    CalibrationSuggestion(
                        "equipment.equip_button",
                        "Botão Equipar",
                        context_name,
                        *bottom_btns[0],
                        0.65,
                        "Botão inferior esquerdo sugerido.",
                    )
                )
            if len(bottom_btns) > 1:
                suggestions.append(
                    CalibrationSuggestion(
                        "equipment.sell_button",
                        "Botão Vender",
                        context_name,
                        *bottom_btns[-1],
                        0.65,
                        "Botão inferior direito sugerido.",
                    )
                )
        return suggestions

    def suggest_for_step(
        self,
        frame_bgr: np.ndarray,
        element_id: str,
        anchor_boxes: dict[str, tuple[int, int, int, int]] | None = None,
    ) -> list[CalibrationSuggestion]:
        """Context-aware ROI suggestions tailored to a specific guided step."""
        if frame_bgr is None or frame_bgr.size == 0:
            return []
        h, w = frame_bgr.shape[:2]
        anchors = anchor_boxes or {}

        if element_id == "forge.auto_button":
            gray = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2GRAY)
            edges = cv2.Canny(gray, 50, 150)
            contours, _ = cv2.findContours(edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
            candidates: list[CalibrationSuggestion] = []
            for cnt in contours:
                bx, by, bw, bh = cv2.boundingRect(cnt)
                if not (28 <= bw <= w // 3 and 22 <= bh <= h // 4):
                    continue
                if bx + bw < int(w * 0.45) and by + bh < int(h * 0.45):
                    continue
                candidates.append(
                    CalibrationSuggestion(
                        "forge.auto_button",
                        "Botão Auto",
                        "Tela principal",
                        bx,
                        by,
                        bw,
                        bh,
                        0.62,
                        "Confiança heurística (geometria/posição em borda) — revise antes de salvar.",
                    )
                )
            candidates.sort(key=lambda s: s.y + s.x, reverse=True)
            return candidates[:3]

        if element_id in ("equipment.indicator_up", "equipment.indicator_down"):
            hsv = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2HSV)
            if element_id == "equipment.indicator_up":
                mask = cv2.inRange(
                    hsv,
                    np.array([35, 70, 70], dtype=np.uint8),
                    np.array([90, 255, 255], dtype=np.uint8),
                )
                label = "Indicador verde de melhoria"
            else:
                m1 = cv2.inRange(
                    hsv,
                    np.array([0, 80, 70], dtype=np.uint8),
                    np.array([12, 255, 255], dtype=np.uint8),
                )
                m2 = cv2.inRange(
                    hsv,
                    np.array([168, 80, 70], dtype=np.uint8),
                    np.array([180, 255, 255], dtype=np.uint8),
                )
                mask = cv2.bitwise_or(m1, m2)
                label = "Indicador vermelho de piora"

            ind_reg = anchors.get("equipment.comparison_indicator_region")
            if ind_reg is not None:
                rx, ry, rw, rh = ind_reg
                reg_mask = np.zeros_like(mask)
                reg_mask[max(0, ry) : min(h, ry + rh), max(0, rx) : min(w, rx + rw)] = mask[
                    max(0, ry) : min(h, ry + rh), max(0, rx) : min(w, rx + rw)
                ]
                mask = reg_mask

            contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            out: list[CalibrationSuggestion] = []
            for cnt in contours:
                bx, by, bw, bh = cv2.boundingRect(cnt)
                if 6 <= bw <= 90 and 6 <= bh <= 90:
                    out.append(
                        CalibrationSuggestion(
                            element_id,
                            label,
                            "Comparação de equipamentos",
                            bx,
                            by,
                            bw,
                            bh,
                            0.64,
                            "Confiança heurística (cor + geometria compacta); verifique se é a seta ao lado do nome.",
                        )
                    )
            return out[:3]

        ctx_map = {
            "forge.auto_dialog": "Menu Auto",
            "forge.rarity_selector": "Menu Auto",
            "forge.hammer_selector": "Menu Auto",
            "forge.start_button": "Menu Auto",
            "forge.rarity_options_region": "Lista de raridades",
            "forge.hammer_options_region": "Lista de martelos",
            "equipment.comparison_dialog": "Comparação de equipamentos",
            "equipment.comparison_indicator_region": "Comparação de equipamentos",
            "equipment.equip_button": "Comparação de equipamentos",
            "equipment.sell_button": "Comparação de equipamentos",
        }
        ctx = ctx_map.get(element_id, "Menu Auto")
        all_sugs = self.suggest_for_context(frame_bgr, ctx)
        exact = [s for s in all_sugs if s.element_id == element_id]
        return exact or all_sugs[:3]
