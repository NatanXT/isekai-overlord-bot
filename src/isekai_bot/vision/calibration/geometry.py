"""Pure coordinate conversion, ROI validation, and lossless BGR cropping."""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from isekai_bot.core.exceptions import CaptureError
from isekai_bot.vision.calibration.models import RegionOfInterest


@dataclass(frozen=True, slots=True)
class ViewportTransform:
    """Bidirectional mapping between canvas coordinates and original image pixels."""

    image_width: int
    image_height: int
    canvas_width: int
    canvas_height: int
    zoom: float = 1.0
    pan_x: float = 0.0
    pan_y: float = 0.0

    @property
    def base_scale(self) -> float:
        if self.image_width <= 0 or self.image_height <= 0:
            return 1.0
        if self.canvas_width <= 0 or self.canvas_height <= 0:
            return 1.0
        return min(self.canvas_width / self.image_width, self.canvas_height / self.image_height)

    @property
    def effective_scale(self) -> float:
        return max(0.05, self.base_scale * max(0.1, self.zoom))

    @property
    def rendered_width(self) -> float:
        return self.image_width * self.effective_scale

    @property
    def rendered_height(self) -> float:
        return self.image_height * self.effective_scale

    @property
    def offset_x(self) -> float:
        """Left letterboxing margin plus horizontal pan in canvas pixels."""
        return ((self.canvas_width - self.rendered_width) / 2.0) + self.pan_x

    @property
    def offset_y(self) -> float:
        """Top letterboxing margin plus vertical pan in canvas pixels."""
        return ((self.canvas_height - self.rendered_height) / 2.0) + self.pan_y

    def canvas_to_image(self, cx: float, cy: float) -> tuple[float, float]:
        """Convert canvas coordinates to fractional original image coordinates."""
        scale = self.effective_scale
        ix = (cx - self.offset_x) / scale
        iy = (cy - self.offset_y) / scale
        return (ix, iy)

    def image_to_canvas(self, ix: float, iy: float) -> tuple[float, float]:
        """Convert original image pixel coordinates to canvas coordinates."""
        scale = self.effective_scale
        cx = (ix * scale) + self.offset_x
        cy = (iy * scale) + self.offset_y
        return (cx, cy)

    def canvas_rect_to_roi_bounds(
        self,
        cx1: float,
        cy1: float,
        cx2: float,
        cy2: float,
    ) -> tuple[int, int, int, int]:
        """Convert arbitrary/inverted canvas drag rectangle to clamped integer [x, y, w, h]."""
        ix1, iy1 = self.canvas_to_image(cx1, cy1)
        ix2, iy2 = self.canvas_to_image(cx2, cy2)

        left = max(0, min(self.image_width, int(math.floor(min(ix1, ix2)))))
        top = max(0, min(self.image_height, int(math.floor(min(iy1, iy2)))))
        right = max(0, min(self.image_width, int(math.ceil(max(ix1, ix2)))))
        bottom = max(0, min(self.image_height, int(math.ceil(max(iy1, iy2)))))

        width = right - left
        height = bottom - top
        if width <= 0 or height <= 0:
            raise ValueError("Região selecionada possui dimensões nulas após recorte aos limites.")
        return (left, top, width, height)

    def roi_bounds_to_canvas_rect(
        self,
        x: int,
        y: int,
        width: int,
        height: int,
    ) -> tuple[float, float, float, float]:
        """Convert integer image [x, y, w, h] to canvas [x1, y1, x2, y2]."""
        cx1, cy1 = self.image_to_canvas(x, y)
        cx2, cy2 = self.image_to_canvas(x + width, y + height)
        return (cx1, cy1, cx2, cy2)


def validate_roi_bounds(
    x: int,
    y: int,
    width: int,
    height: int,
    ref_width: int,
    ref_height: int,
) -> None:
    """Validate semi-open ROI [x, x+width) x [y, y+height) against image dimensions."""
    for val in (x, y, width, height, ref_width, ref_height):
        if isinstance(val, bool) or not isinstance(val, int):
            raise ValueError("Coordenadas da ROI devem ser inteiros válidos.")
    if ref_width <= 0 or ref_height <= 0:
        raise ValueError("Dimensões da imagem de referência devem ser positivas.")
    if x < 0 or y < 0:
        raise ValueError("Coordenadas iniciais da ROI não podem ser negativas.")
    if width <= 0 or height <= 0:
        raise ValueError("Largura e altura da ROI devem ser maiores que zero.")
    if x + width > ref_width or y + height > ref_height:
        raise ValueError(
            f"ROI ({x}, {y}, {width}x{height}) excede os limites da imagem ({ref_width}x{ref_height})."
        )


def compute_normalized_roi(
    x: int,
    y: int,
    width: int,
    height: int,
    ref_width: int,
    ref_height: int,
) -> tuple[float, float, float, float]:
    """Compute [0..1] normalized ROI coordinates after validating bounds."""
    validate_roi_bounds(x, y, width, height, ref_width, ref_height)
    nx = round(x / ref_width, 6)
    ny = round(y / ref_height, 6)
    nw = round(width / ref_width, 6)
    nh = round(height / ref_height, 6)
    for fval in (nx, ny, nw, nh):
        if not math.isfinite(fval):
            raise ValueError("Coordenada normalizada inválida (NaN/Inf).")
    return (nx, ny, nw, nh)


def project_normalized_roi(
    roi: RegionOfInterest,
    target_width: int,
    target_height: int,
) -> tuple[int, int, int, int]:
    """Project normalized ROI onto a new resolution for manual review only."""
    if target_width <= 0 or target_height <= 0:
        raise ValueError("Resolução alvo deve ser positiva.")
    x = max(0, min(target_width - 1, round(roi.normalized_x * target_width)))
    y = max(0, min(target_height - 1, round(roi.normalized_y * target_height)))
    w = max(1, min(target_width - x, round(roi.normalized_width * target_width)))
    h = max(1, min(target_height - y, round(roi.normalized_height * target_height)))
    return (x, y, w, h)


def crop_bgr_region(
    image_bgr: np.ndarray,
    x: int,
    y: int,
    width: int,
    height: int,
) -> np.ndarray:
    """Slice exact semi-open region [y:y+h, x:x+w] from original full-resolution BGR image."""
    if image_bgr is None or image_bgr.ndim != 3:
        raise CaptureError("Imagem BGR inválida para recorte.")
    img_h, img_w = image_bgr.shape[:2]
    validate_roi_bounds(x, y, width, height, img_w, img_h)
    return np.ascontiguousarray(image_bgr[y : y + height, x : x + width])
