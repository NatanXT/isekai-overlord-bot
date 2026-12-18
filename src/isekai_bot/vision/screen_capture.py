"""Screen capture service using MSS for window client regions."""

from __future__ import annotations

import logging
import time
from datetime import datetime
from pathlib import Path
from typing import Protocol

import cv2
import mss
import numpy as np

from isekai_bot.core.exceptions import (
    CaptureBackendError,
    CaptureError,
    CaptureGeometryError,
    WindowMinimizedError,
    WindowUnavailableError,
)
from isekai_bot.platform.windows.window_manager import WindowManager
from isekai_bot.platform.windows.window_models import WindowIdentity, WindowInfo
from isekai_bot.vision.image_models import CaptureResult, CaptureStatus

logger = logging.getLogger(__name__)

OCCLUSION_NOTICE = "Aviso: MSS captura pixels visíveis da tela. Janelas sobrepostas à área do jogo podem aparecer na captura."


class ScreenCaptureBackendProtocol(Protocol):
    """Protocol for raw screen region capture backends."""

    def grab_bgra(self, region: dict[str, int]) -> np.ndarray: ...


class MssScreenBackend:
    """Thread-safe MSS capture backend (opens a fresh context per call)."""

    def grab_bgra(self, region: dict[str, int]) -> np.ndarray:
        try:
            with mss.mss() as sct:
                shot = sct.grab(region)
                return np.asarray(shot, dtype=np.uint8)
        except Exception as exc:
            raise CaptureBackendError(
                f"Falha no backend MSS ao capturar região {region}: {exc}"
            ) from exc


def bgra_to_bgr(bgra: np.ndarray) -> np.ndarray:
    """Convert raw MSS BGRA buffer into canonical OpenCV BGR array."""
    if bgra.ndim != 3 or bgra.shape[2] not in (3, 4):
        raise CaptureBackendError(f"Formato de buffer inesperado recebido do backend: {bgra.shape}")
    if bgra.shape[2] == 3:
        return np.ascontiguousarray(bgra)
    return cv2.cvtColor(bgra, cv2.COLOR_BGRA2BGR)


def validate_capture_geometry(
    window: WindowInfo,
    virtual_bounds: tuple[int, int, int, int] | None = None,
) -> str | None:
    """Validate window state and client geometry prior to capture."""
    if not window.state.is_valid:
        raise WindowUnavailableError("A janela selecionada não é mais válida.")
    if window.state.is_minimized:
        raise WindowMinimizedError(
            "A janela do jogo está minimizada; restaure-a antes de capturar."
        )
    if not window.state.is_visible:
        raise WindowUnavailableError("A janela selecionada não está visível.")
    if not window.geometry.is_valid_client_area():
        raise CaptureGeometryError(
            f"Dimensões inválidas da área cliente: {window.geometry.client_width}x{window.geometry.client_height}."
        )

    if virtual_bounds is None:
        return None

    v_left, v_top, v_width, v_height = virtual_bounds
    if v_width <= 0 or v_height <= 0:
        return None

    v_right = v_left + v_width
    v_bottom = v_top + v_height
    c_left = window.geometry.client_left
    c_top = window.geometry.client_top
    c_right = c_left + window.geometry.client_width
    c_bottom = c_top + window.geometry.client_height

    if c_right <= v_left or c_left >= v_right or c_bottom <= v_top or c_top >= v_bottom:
        raise CaptureGeometryError(
            "A área cliente da janela está totalmente fora da área de trabalho virtual."
        )

    if c_left < v_left or c_top < v_top or c_right > v_right or c_bottom > v_bottom:
        return "A janela está parcialmente fora da área visível; a captura pode conter recortes."

    return None


class ScreenCaptureService:
    """Captures client area of a validated window and exports PNG snapshots."""

    def __init__(self, backend: ScreenCaptureBackendProtocol | None = None) -> None:
        self._backend = backend if backend is not None else MssScreenBackend()

    def capture_window(
        self,
        window_manager: WindowManager,
        expected_identity: WindowIdentity,
    ) -> CaptureResult:
        """Refresh geometry, validate identity/bounds, and capture the client region."""
        started = time.perf_counter()
        timestamp = datetime.now()

        window_before = window_manager.refresh_window(expected_identity)
        virtual_bounds = window_manager.get_virtual_screen_bounds()
        bounds_warning = validate_capture_geometry(window_before, virtual_bounds)

        region = window_before.geometry.as_mss_region()
        raw_bgra = self._backend.grab_bgra(region)
        image_bgr = bgra_to_bgr(raw_bgra)

        height, width = image_bgr.shape[:2]
        if width <= 0 or height <= 0:
            raise CaptureBackendError("Imagem capturada possui dimensões nulas.")

        warnings: list[str] = [OCCLUSION_NOTICE]
        if bounds_warning:
            warnings.append(bounds_warning)

        try:
            window_after = window_manager.refresh_window(expected_identity)
            if window_after.geometry != window_before.geometry:
                warnings.append(
                    "A geometria da janela foi alterada durante a captura; valide a prévia."
                )
        except Exception:
            warnings.append("Não foi possível revalidar a janela após a captura.")

        duration_ms = (time.perf_counter() - started) * 1000.0
        return CaptureResult(
            status=CaptureStatus.SUCCESS,
            timestamp=timestamp,
            width=width,
            height=height,
            geometry=window_before.geometry,
            window_identity=window_before.identity,
            duration_ms=round(duration_ms, 2),
            image_bgr=image_bgr,
            warning_message=" ".join(warnings),
            error_message=None,
        )

    @staticmethod
    def save_capture_png(
        capture: CaptureResult,
        output_dir: Path,
        prefix: str = "capture",
    ) -> Path:
        """Save the original full-resolution capture to a unique PNG file."""
        if not capture.is_success:
            raise CaptureError("Não há captura válida para salvar.")

        output_dir.mkdir(parents=True, exist_ok=True)
        stamp = capture.timestamp.strftime("%Y%m%d_%H%M%S")
        counter = 1
        while True:
            candidate = output_dir / f"{prefix}_{stamp}_{counter:03d}.png"
            if not candidate.exists():
                break
            counter += 1

        pil_image = capture.to_pil_image()
        pil_image.save(candidate, format="PNG")
        logger.info("Captura salva em %s (%dx%d)", candidate, capture.width, capture.height)
        return candidate
