"""Themed action button component with clear active/disabled contrast."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import customtkinter as ctk

from isekai_bot.ui.theme.tokens import ThemeTokens


class ActionButton(ctk.CTkButton):
    """Standardized button supporting semantic variants and distinct disabled state."""

    def __init__(
        self,
        master: ctk.CTkBaseClass,
        text: str,
        tokens: ThemeTokens,
        command: Callable[[], None] | None = None,
        variant: str = "secondary",
        width: int = 120,
    ) -> None:
        self._tokens = tokens
        self._active_fg, self._active_hover = self._resolve_colors(tokens, variant)
        super().__init__(
            master,
            text=text,
            command=command,
            height=tokens.button_height,
            width=width,
            corner_radius=tokens.radius_sm,
            font=(tokens.font_family, tokens.font_size_body, "bold"),
            fg_color=self._active_fg,
            hover_color=self._active_hover,
            text_color=tokens.text_primary,
            text_color_disabled=tokens.disabled_text,
        )

    def configure(self, require_redraw: bool = False, **kwargs: Any) -> None:
        """Visually dim button background when disabled so inactive controls never look active."""
        if "variant" in kwargs:
            variant = str(kwargs.pop("variant"))
            self._active_fg, self._active_hover = self._resolve_colors(self._tokens, variant)
            kwargs.setdefault("fg_color", self._active_fg)
            kwargs.setdefault("hover_color", self._active_hover)
        if "state" in kwargs:
            if kwargs["state"] == "disabled":
                kwargs.setdefault("fg_color", self._tokens.disabled_bg)
            elif kwargs["state"] == "normal":
                kwargs.setdefault("fg_color", self._active_fg)
        super().configure(require_redraw=require_redraw, **kwargs)

    @staticmethod
    def _resolve_colors(tokens: ThemeTokens, variant: str) -> tuple[str, str]:
        if variant == "primary":
            return (tokens.accent, tokens.accent_hover)
        if variant == "success":
            return (tokens.success, tokens.success_hover)
        if variant == "danger":
            return (tokens.error, tokens.error_hover)
        return (tokens.surface_elevated, tokens.border)
