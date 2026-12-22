"""Screen capture service using MSS for window client regions."""

from __future__ import annotations

import ctypes
import logging
import sys
import time
from ctypes import wintypes
from datetime import datetime
from enum import StrEnum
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
PRINT_WINDOW_NOTICE = (
    "Captura direta da janela via Win32 PrintWindow (independente de sobreposição)."
)


class CaptureBackendKind(StrEnum):
    """Supported official Windows capture backends."""

    WGC = "WGC"
    PRINT_WINDOW = "PRINT_WINDOW"
    MSS = "MSS"


class ScreenCaptureBackendProtocol(Protocol):
    """Protocol for raw screen region capture backends."""

    def grab_bgra(self, region: dict[str, int]) -> np.ndarray: ...


def is_frame_black(image_bgr: np.ndarray) -> bool:
    """Return True when a captured frame is uniformly black/empty."""
    if image_bgr is None or image_bgr.size == 0:
        return True
    return float(np.mean(image_bgr)) < 1.5 and float(np.std(image_bgr)) < 0.5


class Win32PrintWindowBackend:
    """Captures window content via official Win32 PrintWindow (PW_RENDERFULLCONTENT)."""

    backend_kind = CaptureBackendKind.PRINT_WINDOW

    def grab_window_client_bgra(self, hwnd: int, geometry) -> np.ndarray:
        if sys.platform != "win32" or not hwnd:
            raise CaptureBackendError("PrintWindow disponível apenas no Windows com HWND válido.")
        import win32con
        import win32gui
        import win32ui

        win_rect = win32gui.GetWindowRect(hwnd)
        w_left, w_top, w_right, w_bottom = win_rect
        w_width = max(1, w_right - w_left)
        w_height = max(1, w_bottom - w_top)

        hwnd_dc = win32gui.GetWindowDC(hwnd)
        if not hwnd_dc:
            raise CaptureBackendError("Falha ao obter WindowDC para PrintWindow.")
        mfc_dc = None
        save_dc = None
        bitmap = None
        try:
            mfc_dc = win32ui.CreateDCFromHandle(hwnd_dc)
            save_dc = mfc_dc.CreateCompatibleDC()
            bitmap = win32ui.CreateBitmap()
            bitmap.CreateCompatibleBitmap(mfc_dc, w_width, w_height)
            save_dc.SelectObject(bitmap)
            # PW_RENDERFULLCONTENT = 0x00000002 (renders DirectX/Unity/DWM content off-occlusion)
            res = ctypes.windll.user32.PrintWindow(
                wintypes.HWND(hwnd),
                wintypes.HDC(save_dc.GetSafeHdc()),
                wintypes.UINT(0x00000002),
            )
            if res == 0:
                raise CaptureBackendError("PrintWindow retornou 0 (renderização não suportada).")
            bmp_str = bitmap.GetBitmapBits(True)
            img = np.frombuffer(bmp_str, dtype=np.uint8).reshape((w_height, w_width, 4))

            c_off_x = max(0, geometry.client_left - w_left)
            c_off_y = max(0, geometry.client_top - w_top)
            c_end_x = min(w_width, c_off_x + geometry.client_width)
            c_end_y = min(w_height, c_off_y + geometry.client_height)
            if c_end_x <= c_off_x or c_end_y <= c_off_y:
                raise CaptureBackendError(
                    "Recorte da área cliente fora dos limites de PrintWindow."
                )
            return np.ascontiguousarray(img[c_off_y:c_end_y, c_off_x:c_end_x])
        finally:
            if bitmap is not None:
                win32gui.DeleteObject(bitmap.GetHandle())
            if save_dc is not None:
                save_dc.DeleteDC()
            if mfc_dc is not None:
                mfc_dc.DeleteDC()
            win32gui.ReleaseDC(hwnd, hwnd_dc)
            _ = win32con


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
    """Captures client area of a validated window (PrintWindow -> MSS fallback) and exports PNG snapshots."""

    def __init__(
        self,
        backend: ScreenCaptureBackendProtocol | None = None,
        prefer_print_window: bool = True,
    ) -> None:
        self._custom_backend = backend is not None
        self._backend = backend if backend is not None else MssScreenBackend()
        self._print_window = Win32PrintWindowBackend()
        self._prefer_print_window = prefer_print_window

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

        used_backend = CaptureBackendKind.MSS.value
        warnings: list[str] = []
        image_bgr: np.ndarray | None = None

        if not self._custom_backend and self._prefer_print_window and sys.platform == "win32":
            try:
                pw_bgra = self._print_window.grab_window_client_bgra(
                    window_before.identity.hwnd, window_before.geometry
                )
                pw_bgr = bgra_to_bgr(pw_bgra)
                if not is_frame_black(pw_bgr):
                    image_bgr = pw_bgr
                    used_backend = CaptureBackendKind.PRINT_WINDOW.value
                    warnings.append(PRINT_WINDOW_NOTICE)
                else:
                    warnings.append("PrintWindow retornou quadro preto; usando fallback MSS.")
            except Exception as exc:
                logger.debug(
                    "PrintWindow indisponível para HWND=%s: %s", window_before.identity.hwnd, exc
                )

        if image_bgr is None:
            region = window_before.geometry.as_mss_region()
            raw_bgra = self._backend.grab_bgra(region)
            image_bgr = bgra_to_bgr(raw_bgra)
            used_backend = CaptureBackendKind.MSS.value
            warnings.append(OCCLUSION_NOTICE)

        height, width = image_bgr.shape[:2]
        if width <= 0 or height <= 0:
            raise CaptureBackendError("Imagem capturada possui dimensões nulas.")

        if bounds_warning:
            warnings.append(bounds_warning)

        try:
            window_after = window_manager.refresh_window(expected_identity)
        except Exception as exc:
            raise CaptureBackendError(
                "Não foi possível revalidar a identidade da janela após a captura."
            ) from exc

        if window_after.geometry != window_before.geometry:
            raise CaptureBackendError(
                "A geometria da janela foi alterada durante a captura; quadro descartado."
            )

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
            capture_backend=used_backend,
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
