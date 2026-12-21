"""Interactive non-destructive ROI selection canvas with explicit Select/Pan tools."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable

import customtkinter as ctk
import cv2
import numpy as np
from PIL import Image, ImageTk

from isekai_bot.ui.theme.tokens import ThemeTokens
from isekai_bot.vision.calibration.geometry import ViewportTransform

HANDLE_RADIUS = 5


class CalibrationCanvas(ctk.CTkFrame):
    """Displays an image with zoom, clamped pan, tool modes, and non-destructive ROI editing."""

    def __init__(
        self,
        master: ctk.CTkBaseClass,
        tokens: ThemeTokens,
        on_roi_changed: Callable[[tuple[int, int, int, int] | None], None],
        on_zoom_changed: Callable[[float], None] | None = None,
        on_tool_changed: Callable[[str], None] | None = None,
    ) -> None:
        super().__init__(
            master,
            fg_color=tokens.bg_secondary,
            corner_radius=tokens.radius_sm,
            border_width=1,
            border_color=tokens.border,
        )
        self._tokens = tokens
        self._on_roi_changed = on_roi_changed
        self._on_zoom_changed = on_zoom_changed
        self._on_tool_changed = on_tool_changed

        self._source_pil: Image.Image | None = None
        self._photo: ImageTk.PhotoImage | None = None
        self._zoom = 1.0
        self._pan_x = 0.0
        self._pan_y = 0.0

        self._tool_mode = "select"  # "select" | "pan"
        self._space_pan_active = False

        self._roi: tuple[int, int, int, int] | None = None
        self._saved_rois: list[tuple[str, tuple[int, int, int, int]]] = []

        self._drag_mode: str | None = None  # "draw" | "move" | "pan" | "resize_<handle>"
        self._drag_start_canvas: tuple[float, float] = (0.0, 0.0)
        self._drag_start_roi: tuple[int, int, int, int] | None = None
        self._pan_start: tuple[float, float] = (0.0, 0.0)

        self.grid_rowconfigure(0, weight=1)
        self.grid_columnconfigure(0, weight=1)

        self._view_canvas = tk.Canvas(
            self,
            bg=tokens.bg_secondary,
            highlightthickness=0,
            cursor="crosshair",
        )
        self._view_canvas.grid(row=0, column=0, sticky="nsew", padx=2, pady=2)

        self._view_canvas.bind("<Configure>", lambda _e: self._redraw())
        self._view_canvas.bind("<ButtonPress-1>", self._on_left_press)
        self._view_canvas.bind("<B1-Motion>", self._on_left_drag)
        self._view_canvas.bind("<ButtonRelease-1>", self._on_left_release)
        self._view_canvas.bind("<ButtonPress-3>", self._on_pan_press)
        self._view_canvas.bind("<B3-Motion>", self._on_pan_drag)
        self._view_canvas.bind("<ButtonRelease-3>", self._on_pan_release)
        self._view_canvas.bind("<FocusOut>", self._on_focus_out)
        self._view_canvas.bind("<MouseWheel>", self._on_mouse_wheel)
        self._view_canvas.bind("<KeyPress-space>", self._on_space_down)
        self._view_canvas.bind("<KeyRelease-space>", self._on_space_up)

    @property
    def tool_mode(self) -> str:
        return self._tool_mode

    @property
    def pan_offset(self) -> tuple[float, float]:
        return (self._pan_x, self._pan_y)

    @property
    def zoom(self) -> float:
        return self._zoom

    def set_tool_mode(self, mode: str) -> None:
        """Switch between 'select' (ROI) and 'pan' (move image) modes."""
        if mode not in {"select", "pan"}:
            return
        self._drag_mode = None
        self._tool_mode = mode
        self._update_cursor()
        if self._on_tool_changed:
            self._on_tool_changed(mode)

    def _update_cursor(self) -> None:
        effective = "pan" if (self._tool_mode == "pan" or self._space_pan_active) else "select"
        self._view_canvas.configure(cursor="fleur" if effective == "pan" else "crosshair")

    def set_image_bgr(self, image_bgr: np.ndarray | None) -> None:
        self._drag_mode = None
        self._photo = None
        self._source_pil = None
        if image_bgr is None:
            self._roi = None
            self._redraw()
            return
        rgb = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2RGB)
        self._source_pil = Image.fromarray(rgb, mode="RGB")
        self.reset_view()

    def set_roi(self, roi: tuple[int, int, int, int] | None, notify: bool = False) -> None:
        self._roi = roi
        self._redraw()
        if notify:
            self._on_roi_changed(roi)

    def set_saved_rois(self, rois: list[tuple[str, tuple[int, int, int, int]]]) -> None:
        self._saved_rois = rois
        self._redraw()

    def zoom_in(self) -> None:
        self._set_zoom(self._zoom * 1.25)

    def zoom_out(self) -> None:
        self._set_zoom(self._zoom / 1.25)

    def reset_view(self) -> None:
        self._zoom = 1.0
        self._pan_x = 0.0
        self._pan_y = 0.0
        self._drag_mode = None
        if self._on_zoom_changed:
            self._on_zoom_changed(self._zoom)
        self._redraw()

    def _set_zoom(self, new_zoom: float) -> None:
        self._zoom = max(0.2, min(8.0, new_zoom))
        self._clamp_pan()
        if self._on_zoom_changed:
            self._on_zoom_changed(self._zoom)
        self._redraw()

    def _clamp_pan(self) -> None:
        """Keep at least part of the image visible inside the canvas."""
        if self._source_pil is None:
            self._pan_x = 0.0
            self._pan_y = 0.0
            return
        cw = max(1, self._view_canvas.winfo_width())
        ch = max(1, self._view_canvas.winfo_height())
        w, h = self._source_pil.size
        tf = ViewportTransform(w, h, cw, ch, self._zoom, 0.0, 0.0)
        max_px = max(80.0, (tf.rendered_width / 2.0) + (cw / 2.0) - 40.0)
        max_py = max(80.0, (tf.rendered_height / 2.0) + (ch / 2.0) - 40.0)
        self._pan_x = max(-max_px, min(max_px, self._pan_x))
        self._pan_y = max(-max_py, min(max_py, self._pan_y))

    def _current_transform(self) -> ViewportTransform | None:
        if self._source_pil is None:
            return None
        w, h = self._source_pil.size
        cw = max(1, self._view_canvas.winfo_width())
        ch = max(1, self._view_canvas.winfo_height())
        return ViewportTransform(w, h, cw, ch, self._zoom, self._pan_x, self._pan_y)

    def _redraw(self) -> None:
        self._view_canvas.delete("all")
        if self._source_pil is None:
            cw = max(200, self._view_canvas.winfo_width())
            ch = max(160, self._view_canvas.winfo_height())
            self._view_canvas.create_text(
                cw // 2,
                ch // 2,
                text="Nenhuma imagem carregada.\nUse 'Capturar nova imagem', 'Abrir histórico' ou 'Importar imagem'.",
                fill=self._tokens.text_secondary,
                font=(self._tokens.font_family, self._tokens.font_size_body),
                justify="center",
            )
            return

        tf = self._current_transform()
        if tf is None:
            return

        disp_w = max(1, int(round(tf.rendered_width)))
        disp_h = max(1, int(round(tf.rendered_height)))
        resized = self._source_pil.resize((disp_w, disp_h), Image.Resampling.NEAREST)
        self._photo = ImageTk.PhotoImage(resized)
        self._view_canvas.create_image(tf.offset_x, tf.offset_y, anchor="nw", image=self._photo)

        for label, (sx, sy, sw, sh) in self._saved_rois:
            c1, c2, c3, c4 = tf.roi_bounds_to_canvas_rect(sx, sy, sw, sh)
            self._view_canvas.create_rectangle(
                c1, c2, c3, c4, outline=self._tokens.text_secondary, dash=(4, 3), width=1
            )
            self._view_canvas.create_text(
                c1 + 4,
                c2 + 4,
                anchor="nw",
                text=label,
                fill=self._tokens.text_secondary,
                font=(self._tokens.font_mono, 9),
            )

        if self._roi is not None:
            rx, ry, rw, rh = self._roi
            x1, y1, x2, y2 = tf.roi_bounds_to_canvas_rect(rx, ry, rw, rh)
            self._view_canvas.create_rectangle(
                x1, y1, x2, y2, outline=self._tokens.accent_hover, width=2
            )
            for _hname, hx, hy in self._handle_positions(x1, y1, x2, y2):
                self._view_canvas.create_rectangle(
                    hx - HANDLE_RADIUS,
                    hy - HANDLE_RADIUS,
                    hx + HANDLE_RADIUS,
                    hy + HANDLE_RADIUS,
                    fill=self._tokens.accent,
                    outline=self._tokens.text_primary,
                )

    @staticmethod
    def _handle_positions(
        x1: float, y1: float, x2: float, y2: float
    ) -> list[tuple[str, float, float]]:
        mx = (x1 + x2) / 2.0
        my = (y1 + y2) / 2.0
        return [
            ("nw", x1, y1),
            ("n", mx, y1),
            ("ne", x2, y1),
            ("e", x2, my),
            ("se", x2, y2),
            ("s", mx, y2),
            ("sw", x1, y2),
            ("w", x1, my),
        ]

    def _on_left_press(self, event: tk.Event) -> None:
        self._view_canvas.focus_set()
        tf = self._current_transform()
        if tf is None:
            return
        cx, cy = float(event.x), float(event.y)

        if self._tool_mode == "pan" or self._space_pan_active:
            self._on_pan_press(event)
            return

        self._drag_start_canvas = (cx, cy)

        if self._roi is not None:
            x1, y1, x2, y2 = tf.roi_bounds_to_canvas_rect(*self._roi)
            for hname, hx, hy in self._handle_positions(x1, y1, x2, y2):
                if abs(cx - hx) <= HANDLE_RADIUS + 3 and abs(cy - hy) <= HANDLE_RADIUS + 3:
                    self._drag_mode = f"resize_{hname}"
                    self._drag_start_roi = self._roi
                    return
            if x1 <= cx <= x2 and y1 <= cy <= y2:
                self._drag_mode = "move"
                self._drag_start_roi = self._roi
                return

        self._drag_mode = "draw"
        self._drag_start_roi = None

    def _on_left_drag(self, event: tk.Event) -> None:
        if self._drag_mode == "pan":
            self._on_pan_drag(event)
            return

        tf = self._current_transform()
        if tf is None or self._drag_mode is None:
            return
        cx, cy = float(event.x), float(event.y)

        if self._drag_mode == "draw":
            try:
                new_roi = tf.canvas_rect_to_roi_bounds(
                    self._drag_start_canvas[0], self._drag_start_canvas[1], cx, cy
                )
                self._roi = new_roi
                self._redraw()
            except ValueError:
                pass
            return

        if self._drag_mode == "move" and self._drag_start_roi is not None:
            ix0, iy0 = tf.canvas_to_image(*self._drag_start_canvas)
            ix1, iy1 = tf.canvas_to_image(cx, cy)
            dx = round(ix1 - ix0)
            dy = round(iy1 - iy0)
            ox, oy, ow, oh = self._drag_start_roi
            nx = max(0, min(tf.image_width - ow, ox + dx))
            ny = max(0, min(tf.image_height - oh, oy + dy))
            self._roi = (nx, ny, ow, oh)
            self._redraw()
            return

        if self._drag_mode.startswith("resize_") and self._drag_start_roi is not None:
            handle = self._drag_mode.split("_", 1)[1]
            ox, oy, ow, oh = self._drag_start_roi
            left, top, right, bottom = ox, oy, ox + ow, oy + oh
            ix, iy = tf.canvas_to_image(cx, cy)
            rx = max(0, min(tf.image_width, round(ix)))
            ry = max(0, min(tf.image_height, round(iy)))

            if "w" in handle:
                left = min(rx, right - 1)
            if "e" in handle:
                right = max(rx, left + 1)
            if "n" in handle:
                top = min(ry, bottom - 1)
            if "s" in handle:
                bottom = max(ry, top + 1)

            self._roi = (left, top, max(1, right - left), max(1, bottom - top))
            self._redraw()

    def _on_left_release(self, _event: tk.Event) -> None:
        was_pan = self._drag_mode == "pan"
        if self._drag_mode is not None:
            self._drag_mode = None
            if not was_pan:
                self._on_roi_changed(self._roi)

    def _on_pan_press(self, event: tk.Event) -> None:
        if self._source_pil is None:
            return
        self._drag_mode = "pan"
        self._pan_start = (float(event.x) - self._pan_x, float(event.y) - self._pan_y)
        self._view_canvas.configure(cursor="fleur")

    def _on_pan_drag(self, event: tk.Event) -> None:
        if self._drag_mode == "pan":
            self._pan_x = float(event.x) - self._pan_start[0]
            self._pan_y = float(event.y) - self._pan_start[1]
            self._clamp_pan()
            self._redraw()

    def _on_pan_release(self, _event: tk.Event) -> None:
        if self._drag_mode == "pan":
            self._drag_mode = None
            self._update_cursor()

    def _on_focus_out(self, _event: tk.Event) -> None:
        self._drag_mode = None
        self._space_pan_active = False
        self._update_cursor()

    def _on_space_down(self, _event: tk.Event) -> None:
        if not self._space_pan_active:
            self._space_pan_active = True
            self._update_cursor()

    def _on_space_up(self, _event: tk.Event) -> None:
        if self._space_pan_active:
            self._space_pan_active = False
            if self._drag_mode == "pan":
                self._drag_mode = None
            self._update_cursor()

    def _on_mouse_wheel(self, event: tk.Event) -> None:
        if self._source_pil is None:
            return
        factor = 1.15 if event.delta > 0 else (1.0 / 1.15)
        self._set_zoom(self._zoom * factor)
