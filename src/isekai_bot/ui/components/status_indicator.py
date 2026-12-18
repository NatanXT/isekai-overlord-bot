"""Status indicator badge component."""

from __future__ import annotations

import customtkinter as ctk

from isekai_bot.ui.theme.tokens import ThemeTokens


class StatusIndicator(ctk.CTkFrame):
    """Displays a colored status dot alongside a concise label."""

    def __init__(self, master: ctk.CTkBaseClass, tokens: ThemeTokens) -> None:
        super().__init__(
            master,
            fg_color=tokens.surface_elevated,
            corner_radius=tokens.radius_sm,
            border_width=1,
            border_color=tokens.border,
        )
        self._tokens = tokens

        self._dot = ctk.CTkLabel(
            self,
            text="●",
            font=(tokens.font_family, tokens.font_size_body, "bold"),
            text_color=tokens.text_secondary,
            width=16,
        )
        self._dot.pack(side="left", padx=(tokens.pad_sm, 2), pady=tokens.pad_xs)

        self._label = ctk.CTkLabel(
            self,
            text="Desconectado",
            font=(tokens.font_family, tokens.font_size_body, "bold"),
            text_color=tokens.text_primary,
        )
        self._label.pack(side="left", padx=(2, tokens.pad_sm), pady=tokens.pad_xs)

    def set_status(self, text: str, tone: str = "neutral") -> None:
        """Update indicator label and semantic color."""
        color_map = {
            "neutral": self._tokens.text_secondary,
            "success": self._tokens.success,
            "warning": self._tokens.warning,
            "error": self._tokens.error,
            "info": self._tokens.info,
        }
        self._dot.configure(text_color=color_map.get(tone, self._tokens.text_secondary))
        self._label.configure(text=text)
