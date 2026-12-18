"""Theme manager wrapping CustomTkinter appearance configuration."""

from __future__ import annotations

import customtkinter as ctk

from isekai_bot.ui.theme.tokens import DARK_TOKENS, ThemeTokens


class ThemeManager:
    """Manages active theme tokens and CustomTkinter appearance mode."""

    def __init__(self, theme_name: str = "dark") -> None:
        self._tokens = DARK_TOKENS
        self.apply_theme(theme_name)

    @property
    def tokens(self) -> ThemeTokens:
        return self._tokens

    def apply_theme(self, theme_name: str) -> None:
        """Apply supported theme mode."""
        if theme_name != "dark":
            theme_name = "dark"
        self._tokens = DARK_TOKENS
        ctk.set_appearance_mode(theme_name)
        ctk.set_default_color_theme("blue")
