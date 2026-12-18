"""Responsive capture preview component preserving original aspect ratio."""

from __future__ import annotations

import customtkinter as ctk
from PIL import Image

from isekai_bot.ui.theme.tokens import ThemeTokens
from isekai_bot.vision.image_models import CaptureResult


class CapturePreview(ctk.CTkFrame):
    """Displays a proportional preview without modifying the original capture."""

    def __init__(self, master: ctk.CTkBaseClass, tokens: ThemeTokens) -> None:
        super().__init__(
            master,
            fg_color=tokens.bg_secondary,
            corner_radius=tokens.radius_sm,
            border_width=1,
            border_color=tokens.border,
        )
        self._tokens = tokens
        self._source_image: Image.Image | None = None
        self._ctk_image: ctk.CTkImage | None = None

        self.grid_rowconfigure(0, weight=1)
        self.grid_columnconfigure(0, weight=1)

        self._image_label = ctk.CTkLabel(
            self,
            text="Nenhuma captura realizada.\nConecte-se à janela do jogo e clique em 'Capturar tela'.",
            font=(tokens.font_family, tokens.font_size_body),
            text_color=tokens.text_secondary,
            justify="center",
        )
        self._image_label.grid(
            row=0, column=0, sticky="nsew", padx=tokens.pad_sm, pady=tokens.pad_sm
        )
        self.bind("<Configure>", self._on_resize)

    def set_capture(self, capture: CaptureResult | None) -> None:
        """Update preview from a CaptureResult without mutating the underlying array."""
        if capture is None or not capture.is_success:
            self.clear()
            return
        self._source_image = capture.to_pil_image()
        self._render_scaled()

    def clear(self) -> None:
        """Clear preview image and restore placeholder text."""
        self._source_image = None
        self._ctk_image = None
        self._image_label.configure(
            image=None,
            text="Nenhuma captura realizada.\nConecte-se à janela do jogo e clique em 'Capturar tela'.",
        )

    def _on_resize(self, _event: object) -> None:
        if self._source_image is not None:
            self._render_scaled()

    def _render_scaled(self) -> None:
        if self._source_image is None:
            return
        avail_w = max(220, self.winfo_width() - 24)
        avail_h = max(160, self.winfo_height() - 24)
        src_w, src_h = self._source_image.size
        if src_w <= 0 or src_h <= 0:
            return

        scale = min(avail_w / src_w, avail_h / src_h, 1.0)
        target_w = max(1, int(src_w * scale))
        target_h = max(1, int(src_h * scale))

        self._ctk_image = ctk.CTkImage(
            light_image=self._source_image,
            dark_image=self._source_image,
            size=(target_w, target_h),
        )
        self._image_label.configure(image=self._ctk_image, text="")
