"""Collapsible and scrollable log viewer panel."""

from __future__ import annotations

from collections.abc import Callable

import customtkinter as ctk

from isekai_bot.core.logger import LogRecordEntry
from isekai_bot.ui.components.action_button import ActionButton
from isekai_bot.ui.theme.tokens import ThemeTokens


class LogPanel(ctk.CTkFrame):
    """Displays live structured logs with collapse/expand, clear-view, and open-folder actions."""

    def __init__(
        self,
        master: ctk.CTkBaseClass,
        tokens: ThemeTokens,
        on_open_folder: Callable[[], None],
        max_lines: int = 400,
        on_toggle_collapse: Callable[[bool], None] | None = None,
    ) -> None:
        super().__init__(
            master,
            fg_color=tokens.surface,
            corner_radius=tokens.radius_md,
            border_width=1,
            border_color=tokens.border,
        )
        self._tokens = tokens
        self._max_lines = max_lines
        self._line_count = 0
        self._total_received = 0
        self._collapsed = False
        self._on_toggle_collapse = on_toggle_collapse

        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)

        header = ctk.CTkFrame(self, fg_color="transparent")
        header.grid(row=0, column=0, sticky="ew", padx=tokens.pad_md, pady=tokens.pad_xs)
        header.grid_columnconfigure(0, weight=1)

        self._title_label = ctk.CTkLabel(
            header,
            text="Logs de execução (0)",
            font=(tokens.font_family, tokens.font_size_section, "bold"),
            text_color=tokens.text_primary,
            anchor="w",
        )
        self._title_label.grid(row=0, column=0, sticky="w")

        btn_bar = ctk.CTkFrame(header, fg_color="transparent")
        btn_bar.grid(row=0, column=1, sticky="e")

        ActionButton(
            btn_bar,
            text="Limpar visualização",
            tokens=tokens,
            command=self.clear_view,
            width=135,
        ).pack(side="left", padx=(0, tokens.pad_xs))

        ActionButton(
            btn_bar,
            text="Abrir pasta",
            tokens=tokens,
            command=on_open_folder,
            width=105,
        ).pack(side="left", padx=(0, tokens.pad_xs))

        self._toggle_btn = ActionButton(
            btn_bar,
            text="Recolher",
            tokens=tokens,
            command=self.toggle_collapsed,
            width=95,
        )
        self._toggle_btn.pack(side="left")

        self._body = ctk.CTkFrame(self, fg_color="transparent")
        self._body.grid(
            row=1,
            column=0,
            sticky="nsew",
            padx=tokens.pad_md,
            pady=(0, tokens.pad_sm),
        )
        self._body.grid_columnconfigure(0, weight=1)
        self._body.grid_rowconfigure(0, weight=1)

        self._textbox = ctk.CTkTextbox(
            self._body,
            fg_color=tokens.bg_secondary,
            text_color=tokens.text_primary,
            border_width=1,
            border_color=tokens.border,
            corner_radius=tokens.radius_sm,
            font=(tokens.font_mono, tokens.font_size_small),
            wrap="word",
            state="disabled",
            height=110,
        )
        self._textbox.grid(row=0, column=0, sticky="nsew")

    @property
    def is_collapsed(self) -> bool:
        return self._collapsed

    def set_collapsed(self, collapsed: bool) -> None:
        if self._collapsed == collapsed:
            return
        self._collapsed = collapsed
        if collapsed:
            self._body.grid_remove()
            self._toggle_btn.configure(text="Expandir")
        else:
            self._body.grid()
            self._toggle_btn.configure(text="Recolher")
        if self._on_toggle_collapse:
            self._on_toggle_collapse(collapsed)

    def toggle_collapsed(self) -> None:
        self.set_collapsed(not self._collapsed)

    def append_entry(self, entry: LogRecordEntry) -> None:
        """Append a log entry to the viewer without touching log files."""
        self._total_received += 1
        self._title_label.configure(text=f"Logs de execução ({self._total_received})")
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
