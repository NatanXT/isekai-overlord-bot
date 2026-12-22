"""Design System standardized dropdown component with keyboard navigation and dark theming."""

from __future__ import annotations

from collections.abc import Callable

import customtkinter as ctk

from isekai_bot.ui.theme.tokens import ThemeTokens


class StyledDropdown(ctk.CTkFrame):
    """Consistent dark-themed dropdown replacing raw CTkOptionMenu across all tabs."""

    def __init__(
        self,
        master: ctk.CTkBaseClass,
        tokens: ThemeTokens,
        variable: ctk.StringVar | None = None,
        values: list[str] | None = None,
        command: Callable[[str], None] | None = None,
        width: int = 180,
        height: int = 32,
        **kwargs,
    ) -> None:
        super().__init__(
            master,
            fg_color=tokens.bg_secondary,
            border_width=1,
            border_color=tokens.border,
            corner_radius=tokens.radius_sm,
            height=height,
            width=width,
        )
        self._tokens = tokens
        self._var = variable or ctk.StringVar(value="")
        self._values: list[str] = list(values or [])
        self._command = command
        self._state = "normal"
        self._popup: ctk.CTkToplevel | None = None
        self._highlight_idx = 0
        self._error_state = False

        self.grid_propagate(False)
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(0, weight=1)

        self._label = ctk.CTkLabel(
            self,
            textvariable=self._var,
            font=(tokens.font_family, tokens.font_size_body),
            text_color=tokens.text_primary,
            anchor="w",
        )
        self._label.grid(row=0, column=0, sticky="ew", padx=(tokens.pad_sm, 2))

        self._arrow = ctk.CTkLabel(
            self,
            text="▾",
            font=(tokens.font_family, tokens.font_size_body),
            text_color=tokens.text_secondary,
            width=20,
        )
        self._arrow.grid(row=0, column=1, sticky="e", padx=(0, tokens.pad_xs))

        for w in (self, self._label, self._arrow):
            w.bind("<Button-1>", self._on_toggle)
            w.bind("<Enter>", self._on_enter)
            w.bind("<Leave>", self._on_leave)
        self.bind("<Return>", self._on_toggle)
        self.bind("<space>", self._on_toggle)
        self.bind("<Down>", lambda _e: self._step_selection(1))
        self.bind("<Up>", lambda _e: self._step_selection(-1))
        self.bind("<Escape>", lambda _e: self._close_popup())

        if self._values and not self._var.get():
            self._var.set(self._values[0])

    def get(self) -> str:
        return self._var.get()

    def set(self, value: str) -> None:
        self._var.set(value)

    def set_error(self, is_error: bool) -> None:
        self._error_state = is_error
        self._sync_border()

    def configure(self, require_redraw: bool = False, **kwargs) -> None:  # type: ignore[override]
        if "values" in kwargs:
            self._values = list(kwargs.pop("values") or [])
        if "state" in kwargs:
            self._state = str(kwargs.pop("state"))
            color = (
                self._tokens.disabled_text
                if self._state == "disabled"
                else self._tokens.text_primary
            )
            self._label.configure(text_color=color)
            self._arrow.configure(
                text_color=self._tokens.disabled_text
                if self._state == "disabled"
                else self._tokens.text_secondary
            )
        if "command" in kwargs:
            self._command = kwargs.pop("command")
        if kwargs:
            super().configure(require_redraw=require_redraw, **kwargs)

    def cget(self, attribute_name: str):  # type: ignore[override]
        if attribute_name == "values":
            return list(self._values)
        if attribute_name == "state":
            return self._state
        return super().cget(attribute_name)

    def _sync_border(self, hovered: bool = False) -> None:
        if self._error_state:
            self.configure(border_color=self._tokens.error)
        elif hovered and self._state != "disabled":
            self.configure(border_color=self._tokens.accent)
        else:
            self.configure(border_color=self._tokens.border)

    def _on_enter(self, _e=None) -> None:
        self._sync_border(hovered=True)

    def _on_leave(self, _e=None) -> None:
        self._sync_border(hovered=False)

    def _step_selection(self, delta: int) -> None:
        if self._state == "disabled" or not self._values:
            return
        cur = self._var.get()
        idx = self._values.index(cur) if cur in self._values else 0
        nxt = max(0, min(len(self._values) - 1, idx + delta))
        self._select_value(self._values[nxt])

    def _on_toggle(self, _e=None) -> None:
        if self._state == "disabled" or not self._values:
            return
        if self._popup is not None and self._popup.winfo_exists():
            self._close_popup()
            return
        self._open_popup()

    def _open_popup(self) -> None:
        self.update_idletasks()
        popup = ctk.CTkToplevel(self)
        popup.overrideredirect(True)
        popup.configure(fg_color=self._tokens.bg_secondary)
        popup.attributes("-topmost", True)
        self._popup = popup

        x = self.winfo_rootx()
        y = self.winfo_rooty() + self.winfo_height() + 2
        w = max(self.winfo_width(), 180)
        row_h = 30
        max_h = min(240, max(36, len(self._values) * row_h + 10))
        sw = popup.winfo_screenwidth()
        sh = popup.winfo_screenheight()
        if y + max_h > sh - 12:
            y = max(8, self.winfo_rooty() - max_h - 2)
        if x + w > sw - 8:
            x = max(8, sw - w - 8)
        popup.geometry(f"{w}x{max_h}+{x}+{y}")

        scroll = ctk.CTkScrollableFrame(
            popup,
            fg_color=self._tokens.bg_secondary,
            border_width=1,
            border_color=self._tokens.accent,
            corner_radius=self._tokens.radius_sm,
        )
        scroll.pack(fill="both", expand=True)
        scroll.grid_columnconfigure(0, weight=1)

        cur = self._var.get()
        for idx, val in enumerate(self._values):
            is_sel = val == cur
            btn = ctk.CTkButton(
                scroll,
                text=val,
                anchor="w",
                height=26,
                corner_radius=self._tokens.radius_sm,
                font=(self._tokens.font_family, self._tokens.font_size_body),
                fg_color=self._tokens.accent if is_sel else "transparent",
                hover_color=self._tokens.surface_elevated,
                text_color=self._tokens.text_primary,
                command=lambda v=val: self._select_value(v),
            )
            btn.grid(row=idx, column=0, sticky="ew", padx=2, pady=1)

        popup.bind("<Escape>", lambda _e: self._close_popup())
        popup.bind("<FocusOut>", lambda _e: self.after(80, self._check_focus_close))
        popup.focus_set()

    def _check_focus_close(self) -> None:
        if self._popup is None or not self._popup.winfo_exists():
            return
        try:
            focused = self._popup.focus_get()
            if focused is None or str(focused).startswith(str(self._popup)) is False:
                self._close_popup()
        except Exception:
            self._close_popup()

    def _close_popup(self) -> None:
        if self._popup is not None and self._popup.winfo_exists():
            self._popup.destroy()
        self._popup = None

    def _select_value(self, value: str) -> None:
        self._var.set(value)
        self._close_popup()
        if callable(self._command):
            self._command(value)
