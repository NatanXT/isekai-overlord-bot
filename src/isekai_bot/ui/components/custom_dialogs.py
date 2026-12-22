"""Themed custom modal dialogs replacing generic messagebox/simpledialog."""

from __future__ import annotations

import contextlib

import customtkinter as ctk

from isekai_bot.ui.components.action_button import ActionButton
from isekai_bot.ui.theme.tokens import ThemeTokens


def _center_on_parent(
    dialog: ctk.CTkToplevel, master: ctk.CTkBaseClass, width: int, height: int
) -> None:
    dialog.update_idletasks()
    px = master.winfo_rootx()
    py = master.winfo_rooty()
    pw = max(width, master.winfo_width())
    ph = max(height, master.winfo_height())
    sw = dialog.winfo_screenwidth()
    sh = dialog.winfo_screenheight()
    x = max(0, min(sw - width, px + (pw - width) // 2))
    y = max(0, min(sh - height, py + (ph - height) // 2))
    dialog.geometry(f"{width}x{height}+{x}+{y}")


class CustomInputDialog(ctk.CTkToplevel):
    """Modal text-input dialog styled with Design System tokens."""

    def __init__(
        self,
        master: ctk.CTkBaseClass,
        tokens: ThemeTokens,
        title: str,
        prompt: str,
        initial_value: str = "",
    ) -> None:
        super().__init__(master)
        self._result: str | None = None
        self.title(title)
        self.configure(fg_color=tokens.bg_primary)
        self.resizable(False, False)
        self.transient(master)
        self.grab_set()

        self.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(
            self,
            text=prompt,
            font=(tokens.font_family, tokens.font_size_body, "bold"),
            text_color=tokens.text_primary,
            anchor="w",
            wraplength=360,
        ).grid(
            row=0, column=0, sticky="ew", padx=tokens.pad_lg, pady=(tokens.pad_lg, tokens.pad_sm)
        )

        self._var = ctk.StringVar(value=initial_value)
        entry = ctk.CTkEntry(
            self,
            textvariable=self._var,
            fg_color=tokens.bg_secondary,
            border_color=tokens.border,
            text_color=tokens.text_primary,
        )
        entry.grid(row=1, column=0, sticky="ew", padx=tokens.pad_lg, pady=(0, tokens.pad_md))
        entry.bind("<Return>", lambda _e: self._on_ok())
        self.bind("<Escape>", lambda _e: self._on_cancel())
        self.protocol("WM_DELETE_WINDOW", self._on_cancel)

        btns = ctk.CTkFrame(self, fg_color="transparent")
        btns.grid(row=2, column=0, sticky="e", padx=tokens.pad_lg, pady=(0, tokens.pad_md))
        ActionButton(btns, "Cancelar", tokens, command=self._on_cancel, width=95).pack(
            side="left", padx=(0, tokens.pad_sm)
        )
        ActionButton(
            btns, "Confirmar", tokens, command=self._on_ok, variant="primary", width=105
        ).pack(side="left")

        _center_on_parent(self, master, 400, 170)
        entry.focus_set()
        entry.icursor("end")

    def _on_ok(self) -> None:
        self._result = self._var.get()
        self.destroy()

    def _on_cancel(self) -> None:
        self._result = None
        self.destroy()

    @classmethod
    def ask(
        cls,
        master: ctk.CTkBaseClass,
        tokens: ThemeTokens,
        title: str,
        prompt: str,
        initial_value: str = "",
    ) -> str | None:
        dlg = cls(master, tokens, title, prompt, initial_value)
        master.wait_window(dlg)
        return dlg._result


class CustomConfirmDialog(ctk.CTkToplevel):
    """Modal 2-way or 3-way confirmation dialog styled with Design System tokens."""

    def __init__(
        self,
        master: ctk.CTkBaseClass,
        tokens: ThemeTokens,
        title: str,
        message: str,
        three_way: bool = False,
        destructive: bool = False,
        confirm_label: str = "Confirmar",
    ) -> None:
        super().__init__(master)
        self._result: bool | None = None
        self.title(title)
        self.configure(fg_color=tokens.bg_primary)
        self.resizable(True, True)
        self.transient(master)
        self.grab_set()

        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(0, weight=1)

        body = ctk.CTkScrollableFrame(
            self,
            fg_color=tokens.bg_secondary,
            border_width=1,
            border_color=tokens.border,
            corner_radius=tokens.radius_sm,
        )
        body.grid(
            row=0,
            column=0,
            sticky="nsew",
            padx=tokens.pad_lg,
            pady=(tokens.pad_lg, tokens.pad_sm),
        )
        body.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            body,
            text=message,
            font=(tokens.font_family, tokens.font_size_body),
            text_color=tokens.text_primary,
            justify="left",
            anchor="nw",
            wraplength=440,
        ).grid(row=0, column=0, sticky="ew", padx=tokens.pad_md, pady=tokens.pad_md)

        btns = ctk.CTkFrame(self, fg_color="transparent")
        btns.grid(row=1, column=0, sticky="e", padx=tokens.pad_lg, pady=(0, tokens.pad_md))

        if three_way:
            ActionButton(
                btns, "Cancelar", tokens, command=lambda: self._finish(None), width=95
            ).pack(side="left", padx=(0, tokens.pad_xs))
            ActionButton(
                btns,
                "Descartar",
                tokens,
                command=lambda: self._finish(False),
                variant="danger",
                width=95,
            ).pack(side="left", padx=tokens.pad_xs)
            ActionButton(
                btns,
                "Salvar",
                tokens,
                command=lambda: self._finish(True),
                variant="success",
                width=95,
            ).pack(side="left", padx=(tokens.pad_xs, 0))
        else:
            ActionButton(
                btns, "Cancelar", tokens, command=lambda: self._finish(False), width=100
            ).pack(side="left", padx=(0, tokens.pad_sm))
            ActionButton(
                btns,
                confirm_label,
                tokens,
                command=lambda: self._finish(True),
                variant="danger" if destructive else "primary",
                width=140,
            ).pack(side="left")

        self.bind("<Escape>", lambda _e: self._finish(None if three_way else False))
        self.protocol("WM_DELETE_WINDOW", lambda: self._finish(None if three_way else False))
        line_count = max(3, message.count("\n") + 1 + len(message) // 55)
        sh = self.winfo_screenheight()
        dlg_h = min(max(210, 115 + line_count * 22), max(280, sh - 100))
        _center_on_parent(self, master, 520, dlg_h)
        self.minsize(420, 200)
        self.after(10, self.focus_set)

    def _finish(self, val: bool | None) -> None:
        self._result = val
        with contextlib.suppress(Exception):
            self.grab_release()
        self.destroy()

    @classmethod
    def ask_confirm(
        cls,
        master: ctk.CTkBaseClass,
        tokens: ThemeTokens,
        title: str,
        message: str,
        destructive: bool = False,
        confirm_label: str = "Confirmar",
    ) -> bool:
        dlg = cls(
            master,
            tokens,
            title,
            message,
            three_way=False,
            destructive=destructive,
            confirm_label=confirm_label,
        )
        master.wait_window(dlg)
        return bool(dlg._result)

    @classmethod
    def ask_save_discard_cancel(
        cls,
        master: ctk.CTkBaseClass,
        tokens: ThemeTokens,
        title: str,
        message: str,
    ) -> bool | None:
        dlg = cls(master, tokens, title, message, three_way=True)
        master.wait_window(dlg)
        return dlg._result
