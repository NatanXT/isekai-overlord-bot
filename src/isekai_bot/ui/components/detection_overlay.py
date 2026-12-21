"""Non-destructive detection overlay widget for visual recognition diagnostics."""

from __future__ import annotations

import contextlib

import customtkinter as ctk
import cv2
import numpy as np
from PIL import Image, ImageDraw

from isekai_bot.ui.theme.tokens import ThemeTokens
from isekai_bot.vision.recognition.models import (
    GameStateSnapshot,
    ProposedActionDecision,
    RecognitionStatus,
)


class DetectionOverlay(ctk.CTkFrame):
    """Displays an annotated copy of the analyzed frame with detected ROIs and scores."""

    def __init__(self, master: ctk.CTkBaseClass, tokens: ThemeTokens) -> None:
        super().__init__(
            master,
            fg_color=tokens.bg_secondary,
            corner_radius=tokens.radius_md,
            border_width=1,
            border_color=tokens.border,
        )
        self._tokens = tokens
        self._annotated_pil: Image.Image | None = None
        self._ctk_image: ctk.CTkImage | None = None

        self.grid_rowconfigure(0, weight=1)
        self.grid_columnconfigure(0, weight=1)

        self._image_label = ctk.CTkLabel(
            self,
            text="Nenhuma análise executada.\nConecte o jogo ou carregue uma imagem para simular o reconhecimento.",
            font=(tokens.font_family, tokens.font_size_body),
            text_color=tokens.text_secondary,
            justify="center",
        )
        self._image_label.grid(
            row=0, column=0, sticky="nsew", padx=tokens.pad_sm, pady=tokens.pad_sm
        )
        self.bind("<Configure>", self._on_resize)

    def clear(self) -> None:
        self._annotated_pil = None
        self._ctk_image = None
        self._image_label.configure(
            image=None,
            text="Nenhuma análise executada.",
        )

    def set_result(
        self,
        frame_bgr: np.ndarray,
        snapshot: GameStateSnapshot,
        decision: ProposedActionDecision,
    ) -> None:
        rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
        pil_img = Image.fromarray(rgb)
        draw = ImageDraw.Draw(pil_img)

        for res in snapshot.element_results.values():
            if res.search_region is not None and res.status in (
                RecognitionStatus.DETECTED,
                RecognitionStatus.AMBIGUOUS,
            ):
                sr = res.search_region
                draw.rectangle(
                    [sr.x, sr.y, sr.x + sr.width, sr.y + sr.height],
                    outline="#38BDF8",
                    width=1,
                )

            if res.detected_box is not None and res.status in (
                RecognitionStatus.DETECTED,
                RecognitionStatus.AMBIGUOUS,
            ):
                b = res.detected_box
                color = "#22C55E" if res.status == RecognitionStatus.DETECTED else "#F59E0B"
                draw.rectangle([b.x, b.y, b.x + b.width, b.y + b.height], outline=color, width=3)
                tag = f"{res.element_id} ({res.score:.2f})"
                ty = max(2, b.y - 14)
                draw.text((b.x, ty), tag, fill=color)

        if (
            snapshot.indicator_result is not None
            and snapshot.indicator_result.region_used is not None
        ):
            ir = snapshot.indicator_result.region_used
            draw.rectangle(
                [ir.x, ir.y, ir.x + ir.width, ir.y + ir.height],
                outline="#EAB308",
                width=2,
            )

        if decision.target_box is not None:
            tb = decision.target_box
            draw.rectangle(
                [tb.x - 2, tb.y - 2, tb.x + tb.width + 2, tb.y + tb.height + 2],
                outline="#A855F7",
                width=2,
            )

        self._annotated_pil = pil_img
        self._render_scaled()

    def _on_resize(self, _event: object) -> None:
        if self._annotated_pil is not None:
            self._render_scaled()

    def _render_scaled(self) -> None:
        if self._annotated_pil is None:
            return
        w = max(200, self.winfo_width() - 24)
        h = max(160, self.winfo_height() - 24)
        iw, ih = self._annotated_pil.size
        scale = min(w / iw, h / ih)
        disp_w = max(1, int(round(iw * scale)))
        disp_h = max(1, int(round(ih * scale)))
        with contextlib.suppress(Exception):
            self._ctk_image = ctk.CTkImage(
                light_image=self._annotated_pil,
                dark_image=self._annotated_pil,
                size=(disp_w, disp_h),
            )
            self._image_label.configure(image=self._ctk_image, text="")
