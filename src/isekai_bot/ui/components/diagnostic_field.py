"""Key-value diagnostic row component."""

from __future__ import annotations

import customtkinter as ctk

from isekai_bot.ui.theme.tokens import ThemeTokens

UNAVAILABLE_TEXT = "Não disponível"


class DiagnosticField(ctk.CTkFrame):
    """Displays a diagnostic label and its current value."""

    def __init__(self, master: ctk.CTkBaseClass, label: str, tokens: ThemeTokens) -> None:
        super().__init__(master, fg_color="transparent")
        self.grid_columnconfigure(1, weight=1)

        self._key_label = ctk.CTkLabel(
            self,
            text=f"{label}:",
            font=(tokens.font_family, tokens.font_size_body, "bold"),
            text_color=tokens.text_secondary,
            anchor="w",
            width=155,
        )
        self._key_label.grid(row=0, column=0, sticky="w", padx=(0, tokens.pad_sm), pady=2)

        self._value_label = ctk.CTkLabel(
            self,
            text=UNAVAILABLE_TEXT,
            font=(tokens.font_family, tokens.font_size_body),
            text_color=tokens.text_primary,
            anchor="w",
        )
        self._value_label.grid(row=0, column=1, sticky="ew", pady=2)

    def set_value(self, value: str | None) -> None:
        """Update displayed value, falling back to 'Não disponível'."""
        cleaned = value.strip() if isinstance(value, str) else ""
        self._value_label.configure(text=cleaned if cleaned else UNAVAILABLE_TEXT)
