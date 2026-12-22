"""Modal selector for managed historical captures with on-demand thumbnail preview."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from pathlib import Path

import customtkinter as ctk
from PIL import Image, ImageTk

from isekai_bot.ui.components.action_button import ActionButton
from isekai_bot.ui.components.styled_dropdown import StyledDropdown
from isekai_bot.ui.theme.tokens import ThemeTokens
from isekai_bot.vision.capture_storage import ManagedCaptureEntry


class HistoricalCaptureDialog(ctk.CTkToplevel):
    """Allows explicit user selection of a historical capture with on-demand thumbnail."""

    def __init__(
        self,
        master: ctk.CTkBaseClass,
        tokens: ThemeTokens,
        list_captures: Callable[[], list[ManagedCaptureEntry]],
        resolve_path: Callable[[ManagedCaptureEntry], Path],
        on_selected: Callable[[ManagedCaptureEntry], None],
    ) -> None:
        super().__init__(master)
        self._tokens = tokens
        self._list_captures = list_captures
        self._resolve_path = resolve_path
        self._on_selected = on_selected

        self._entries: list[ManagedCaptureEntry] = []
        self._entry_map: dict[str, ManagedCaptureEntry] = {}
        self._selected_var = ctk.StringVar(value="")
        self._only_protected_var = ctk.BooleanVar(value=False)
        self._sort_var = ctk.StringVar(value="Mais recentes")
        self._thumb_photo: ImageTk.PhotoImage | None = None

        self.title("Selecionar captura histórica")
        self.geometry("740x460")
        self.minsize(640, 400)
        self.configure(fg_color=tokens.bg_primary)
        self.transient(master)
        self.grab_set()

        self._build_ui()
        self._reload_list()

    def _build_ui(self) -> None:
        t = self._tokens
        self.grid_columnconfigure(0, weight=3)
        self.grid_columnconfigure(1, weight=2)
        self.grid_rowconfigure(1, weight=1)

        top = ctk.CTkFrame(self, fg_color=t.surface, corner_radius=t.radius_sm)
        top.grid(
            row=0, column=0, columnspan=2, sticky="ew", padx=t.pad_md, pady=(t.pad_md, t.pad_xs)
        )

        ctk.CTkCheckBox(
            top,
            text="Somente protegidas",
            variable=self._only_protected_var,
            command=self._reload_list,
        ).pack(side="left", padx=t.pad_sm, pady=t.pad_xs)

        StyledDropdown(
            top,
            tokens=t,
            variable=self._sort_var,
            values=["Mais recentes", "Mais antigas"],
            command=lambda _v: self._reload_list(),
            width=140,
        ).pack(side="left", padx=t.pad_sm, pady=t.pad_xs)

        ActionButton(top, "Atualizar", t, command=self._reload_list, width=100).pack(
            side="right", padx=t.pad_sm, pady=t.pad_xs
        )

        # Left list
        list_frame = ctk.CTkFrame(self, fg_color=t.surface, corner_radius=t.radius_sm)
        list_frame.grid(row=1, column=0, sticky="nsew", padx=(t.pad_md, t.pad_xs), pady=t.pad_xs)
        list_frame.grid_rowconfigure(0, weight=1)
        list_frame.grid_columnconfigure(0, weight=1)

        self._listbox = tk.Listbox(
            list_frame,
            bg=t.bg_secondary,
            fg=t.text_primary,
            selectbackground=t.accent,
            selectforeground=t.text_primary,
            font=(t.font_mono, t.font_size_small),
            borderwidth=0,
            highlightthickness=0,
        )
        self._listbox.grid(row=0, column=0, sticky="nsew", padx=t.pad_sm, pady=t.pad_sm)
        self._listbox.bind("<<ListboxSelect>>", self._on_list_select)
        self._listbox.bind("<Double-Button-1>", lambda _e: self._confirm_selection())

        # Right on-demand thumbnail & metadata
        preview_frame = ctk.CTkFrame(self, fg_color=t.surface, corner_radius=t.radius_sm)
        preview_frame.grid(row=1, column=1, sticky="nsew", padx=(t.pad_xs, t.pad_md), pady=t.pad_xs)
        preview_frame.grid_rowconfigure(0, weight=1)
        preview_frame.grid_columnconfigure(0, weight=1)

        self._thumb_label = tk.Label(
            preview_frame,
            text="Selecione uma captura",
            bg=t.bg_secondary,
            fg=t.text_secondary,
            font=(t.font_family, t.font_size_small),
        )
        self._thumb_label.grid(row=0, column=0, sticky="nsew", padx=t.pad_sm, pady=t.pad_sm)

        self._meta_label = ctk.CTkLabel(
            preview_frame,
            text="",
            font=(t.font_family, t.font_size_small),
            text_color=t.text_secondary,
            justify="left",
            anchor="w",
        )
        self._meta_label.grid(row=1, column=0, sticky="ew", padx=t.pad_sm, pady=(0, t.pad_sm))

        bottom = ctk.CTkFrame(self, fg_color="transparent")
        bottom.grid(
            row=2, column=0, columnspan=2, sticky="ew", padx=t.pad_md, pady=(t.pad_xs, t.pad_md)
        )

        ActionButton(bottom, "Cancelar", t, command=self.destroy, width=110).pack(
            side="right", padx=(t.pad_xs, 0)
        )
        ActionButton(
            bottom,
            "Abrir selecionada",
            t,
            command=self._confirm_selection,
            variant="primary",
            width=150,
        ).pack(side="right")

    def _reload_list(self) -> None:
        self._listbox.delete(0, tk.END)
        self._entry_map.clear()
        self._thumb_photo = None
        self._thumb_label.configure(image="", text="Selecione uma captura")
        self._meta_label.configure(text="")

        entries = self._list_captures()
        if self._only_protected_var.get():
            entries = [e for e in entries if e.protected]
        entries.sort(
            key=lambda e: e.created_at,
            reverse=(self._sort_var.get() == "Mais recentes"),
        )
        self._entries = entries

        for idx, entry in enumerate(entries):
            tag = "[PROT]" if entry.protected else "[TEMP]"
            label = f"{tag} {entry.filename} | {entry.width}x{entry.height} | {entry.size_bytes // 1024} KB"
            self._listbox.insert(idx, label)
            self._entry_map[str(idx)] = entry

        if entries:
            self._listbox.selection_set(0)
            self._show_entry_preview(entries[0])

    def _on_list_select(self, _event: object) -> None:
        sel = self._listbox.curselection()
        if not sel:
            return
        entry = self._entry_map.get(str(sel[0]))
        if entry is not None:
            self._show_entry_preview(entry)

    def _show_entry_preview(self, entry: ManagedCaptureEntry) -> None:
        self._meta_label.configure(
            text=(
                f"Arquivo: {entry.filename}\n"
                f"Data: {entry.created_at}\n"
                f"Resolução: {entry.width}x{entry.height} | {entry.size_bytes // 1024} KB\n"
                f"Estado: {'Protegida' if entry.protected else 'Temporária'}"
            )
        )
        path = self._resolve_path(entry)
        if not path.exists():
            self._thumb_photo = None
            self._thumb_label.configure(image="", text="Arquivo removido pela retenção.")
            return
        try:
            with Image.open(path) as img:
                rgb = img.convert("RGB")
                rgb.thumbnail((240, 200), Image.Resampling.BILINEAR)
                self._thumb_photo = ImageTk.PhotoImage(rgb)
                self._thumb_label.configure(image=self._thumb_photo, text="")
        except Exception:
            self._thumb_photo = None
            self._thumb_label.configure(image="", text="Prévia indisponível.")

    def _confirm_selection(self) -> None:
        sel = self._listbox.curselection()
        if not sel:
            return
        entry = self._entry_map.get(str(sel[0]))
        if entry is None:
            return
        path = self._resolve_path(entry)
        if not path.exists():
            self._reload_list()
            return
        self._on_selected(entry)
        self.destroy()
