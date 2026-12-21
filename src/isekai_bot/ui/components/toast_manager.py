"""Non-blocking toast notification manager integrated with the Design System."""

from __future__ import annotations

import contextlib
from dataclasses import dataclass

import customtkinter as ctk

from isekai_bot.ui.theme.tokens import ThemeTokens

MAX_VISIBLE_TOASTS = 3


@dataclass(slots=True)
class _ToastItem:
    frame: ctk.CTkFrame
    after_id: str | None


class ToastManager:
    """Renders bounded, dismissible toast notifications inside a parent window."""

    def __init__(self, master: ctk.CTkBaseClass, tokens: ThemeTokens) -> None:
        self._master = master
        self._tokens = tokens
        self._items: list[_ToastItem] = []

        self._container = ctk.CTkFrame(master, fg_color="transparent", width=1, height=1)
        self._placed = False

    @property
    def active_count(self) -> int:
        return len(self._items)

    def show(self, message: str, level: str = "info") -> None:
        """Display a toast ('success' | 'info' | 'warning' | 'error')."""
        while len(self._items) >= MAX_VISIBLE_TOASTS:
            self._dismiss(self._items[0])

        t = self._tokens
        palette = {
            "success": (t.toast_success_bg, t.success),
            "info": (t.toast_info_bg, t.info),
            "warning": (t.toast_warning_bg, t.warning),
            "error": (t.toast_error_bg, t.error),
        }
        bg, border_col = palette.get(level, (t.toast_info_bg, t.info))

        card = ctk.CTkFrame(
            self._container,
            fg_color=bg,
            border_width=1,
            border_color=border_col,
            corner_radius=t.radius_sm,
        )
        card.pack(side="top", fill="x", pady=(4, 0))

        lbl = ctk.CTkLabel(
            card,
            text=message,
            font=(t.font_family, t.font_size_small, "bold"),
            text_color=t.text_primary,
            wraplength=340,
            justify="left",
            anchor="w",
        )
        lbl.pack(side="left", padx=(t.pad_sm, t.pad_xs), pady=t.pad_xs)

        item = _ToastItem(frame=card, after_id=None)

        close_btn = ctk.CTkButton(
            card,
            text="×",
            width=22,
            height=22,
            fg_color="transparent",
            hover_color=t.surface_hover,
            text_color=t.text_secondary,
            command=lambda i=item: self._dismiss(i),
        )
        close_btn.pack(side="right", padx=(0, t.pad_xs), pady=t.pad_xs)

        durations = {"success": 3500, "info": 3500, "warning": 5500}
        delay = durations.get(level)
        if delay is not None:
            item.after_id = self._master.after(delay, lambda i=item: self._dismiss(i))

        if not self._placed:
            self._container.place(relx=1.0, rely=1.0, x=-18, y=-42, anchor="se")
            self._placed = True
        self._items.append(item)
        self._container.lift()

    def _dismiss(self, item: _ToastItem) -> None:
        if item not in self._items:
            return
        self._items.remove(item)
        if item.after_id is not None:
            with contextlib.suppress(Exception):
                self._master.after_cancel(item.after_id)
        with contextlib.suppress(Exception):
            item.frame.destroy()
        if not self._items and self._placed:
            with contextlib.suppress(Exception):
                self._container.place_forget()
            self._placed = False

    def clear_all(self) -> None:
        for item in list(self._items):
            self._dismiss(item)
