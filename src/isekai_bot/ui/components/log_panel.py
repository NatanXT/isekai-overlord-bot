"""Scrollable log viewer panel."""

from __future__ import annotations

from collections.abc import Callable

import customtkinter as ctk

from isekai_bot.core.logger import LogRecordEntry
from isekai_bot.ui.components.action_button import ActionButton
from isekai_bot.ui.theme.tokens import ThemeTokens


class LogPanel(ctk.CTkFrame):
    """Displays live structured logs with clear-view and open-folder actions."""

    def __init__(
        self,
        master: ctk.CTkBaseClass,
        tokens: ThemeTokens,
        on_open_folder: Callable[[], None],
        max_lines: int = 400,
    ) -> None:
        super().__init__(master, fg_color="transparent")
        self._tokens = tokens
        self._max_lines = max_lines
        self._line_count = 0

        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(0, weight=1)

        self._textbox = ctk.CTkTextbox(
            self,
            fg_color=tokens.bg_secondary,
            text_color=tokens.text_primary,
            border_width=1,
            border_color=tokens.border,
            corner_radius=tokens.radius_sm,
            font=(tokens.font_mono, tokens.font_size_small),
            wrap="word",
            state="disabled",
            height=135,
        )
        self._textbox.grid(row=0, column=0, sticky="nsew", pady=(0, tokens.pad_sm))

        actions = ctk.CTkFrame(self, fg_color="transparent")
        actions.grid(row=1, column=0, sticky="ew")

        ActionButton(
            actions,
            text="Limpar visualização",
            tokens=tokens,
            command=self.clear_view,
            width=155,
        ).pack(side="left", padx=(0, tokens.pad_sm))

        ActionButton(
            actions,
            text="Abrir pasta de logs",
            tokens=tokens,
            command=on_open_folder,
            width=155,
        ).pack(side="left")

    def append_entry(self, entry: LogRecordEntry) -> None:
        """Append a log entry to the viewer without touching log files."""
        line = f"[{entry.timestamp}] {entry.level:<8} | {entry.message}\n"
        self._textbox.configure(state="normal")
        self._textbox.insert("end", line)
        self._line_count += 1
        if self._line_count > self._max_lines:
            self._textbox.delete("1.0", "2.0")
            self._line_count -= 1
        self._textbox.see("end")
        self._textbox.configure(state="disabled")

    def clear_view(self) -> None:
        """Clear only the on-screen log buffer."""
        self._textbox.configure(state="normal")
        self._textbox.delete("1.0", "end")
        self._textbox.configure(state="disabled")
        self._line_count = 0
