"""Reusable section card container."""

from __future__ import annotations

import customtkinter as ctk

from isekai_bot.ui.theme.tokens import ThemeTokens


class SectionCard(ctk.CTkFrame):
    """Card container with consistent border, title, and body frame."""

    def __init__(self, master: ctk.CTkBaseClass, title: str, tokens: ThemeTokens) -> None:
        super().__init__(
            master,
            fg_color=tokens.surface,
            corner_radius=tokens.radius_md,
            border_width=1,
            border_color=tokens.border,
        )
        self._tokens = tokens
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)

        header = ctk.CTkLabel(
            self,
            text=title,
            font=(tokens.font_family, tokens.font_size_section, "bold"),
            text_color=tokens.text_primary,
            anchor="w",
        )
        header.grid(
            row=0,
            column=0,
            sticky="ew",
            padx=tokens.pad_md,
            pady=(tokens.pad_md, tokens.pad_xs),
        )

        self.body = ctk.CTkFrame(self, fg_color="transparent")
        self.body.grid(
            row=1,
            column=0,
            sticky="nsew",
            padx=tokens.pad_md,
            pady=(0, tokens.pad_md),
        )
