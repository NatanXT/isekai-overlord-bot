"""Image and capture result models with explicit channel conventions."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

import cv2
import numpy as np
from PIL import Image

from isekai_bot.core.exceptions import CaptureError
from isekai_bot.platform.windows.window_models import WindowGeometry, WindowIdentity


class ImageChannelFormat(StrEnum):
    """Explicit pixel channel order conventions across layers."""

    BGRA = "BGRA"  # Raw MSS output
    BGR = "BGR"  # OpenCV canonical format
    RGB = "RGB"  # Pillow / CustomTkinter UI format


class CaptureStatus(StrEnum):
    """Outcome of a screen capture attempt."""

    SUCCESS = "SUCCESS"
    FAILED = "FAILED"


@dataclass(frozen=True, slots=True)
class CaptureResult:
    """Immutable result of capturing a window client area."""

    status: CaptureStatus
    timestamp: datetime
    width: int
    height: int
    geometry: WindowGeometry | None
    window_identity: WindowIdentity | None
    duration_ms: float
    image_bgr: np.ndarray | None
    warning_message: str | None = None
    error_message: str | None = None
    capture_backend: str = "MSS"

    @property
    def is_success(self) -> bool:
        """Return True when capture succeeded and holds a valid image buffer."""
        return (
            self.status == CaptureStatus.SUCCESS
            and self.image_bgr is not None
            and self.width > 0
            and self.height > 0
        )

    def to_rgb_array(self) -> np.ndarray:
        """Return a contiguous RGB numpy array suitable for UI rendering."""
        if self.image_bgr is None:
            raise CaptureError("Nenhuma imagem disponível no resultado da captura.")
        return cv2.cvtColor(self.image_bgr, cv2.COLOR_BGR2RGB)

    def to_pil_image(self) -> Image.Image:
        """Convert the captured BGR frame into an RGB Pillow Image."""
        rgb = self.to_rgb_array()
        return Image.fromarray(rgb, mode="RGB")
