"""Windows DPI awareness configuration and per-window/monitor DPI queries."""

from __future__ import annotations

import ctypes
import logging
import sys
from dataclasses import dataclass

logger = logging.getLogger(__name__)

DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = ctypes.c_void_p(-4)
PROCESS_PER_MONITOR_DPI_AWARE = 2
MDT_EFFECTIVE_DPI = 0


@dataclass(frozen=True, slots=True)
class DpiAwarenessResult:
    """Outcome of configuring process DPI awareness."""

    applied: bool
    mode: str
    detail: str


def dpi_to_scale_percent(dpi: int | None) -> int | None:
    """Convert raw DPI (96 = 100%) into an integer percentage."""
    if dpi is None or dpi <= 0:
        return None
    return round((dpi / 96.0) * 100)


def configure_dpi_awareness() -> DpiAwarenessResult:
    """Enable Per-Monitor DPI Awareness V2 before creating any GUI windows."""
    if sys.platform != "win32":
        return DpiAwarenessResult(
            applied=False,
            mode="unsupported",
            detail="DPI awareness do Windows disponível apenas em win32.",
        )

    try:
        user32 = ctypes.windll.user32
        if hasattr(user32, "SetProcessDpiAwarenessContext"):
            user32.SetProcessDpiAwarenessContext.argtypes = [ctypes.c_void_p]
            user32.SetProcessDpiAwarenessContext.restype = ctypes.c_bool
            if user32.SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2):
                return DpiAwarenessResult(
                    applied=True,
                    mode="PerMonitorV2",
                    detail="SetProcessDpiAwarenessContext(PER_MONITOR_AWARE_V2) aplicado.",
                )
    except Exception as exc:
        logger.debug("Falha ao aplicar PerMonitorV2: %s", exc)

    try:
        shcore = ctypes.windll.shcore
        if hasattr(shcore, "SetProcessDpiAwareness"):
            hr = shcore.SetProcessDpiAwareness(PROCESS_PER_MONITOR_DPI_AWARE)
            if hr in (0, -2147024891):  # S_OK or E_ACCESSDENIED (already set)
                return DpiAwarenessResult(
                    applied=True,
                    mode="PerMonitorV1",
                    detail=f"SetProcessDpiAwareness(2) retornou {hr}.",
                )
    except Exception as exc:
        logger.debug("Falha ao aplicar SetProcessDpiAwareness: %s", exc)

    try:
        user32 = ctypes.windll.user32
        if hasattr(user32, "SetProcessDPIAware") and user32.SetProcessDPIAware():
            return DpiAwarenessResult(
                applied=True,
                mode="SystemAware",
                detail="SetProcessDPIAware() aplicado como fallback.",
            )
    except Exception as exc:
        logger.warning("Não foi possível configurar DPI awareness: %s", exc)

    return DpiAwarenessResult(
        applied=False,
        mode="default",
        detail="Mantido comportamento DPI padrão do sistema.",
    )


def get_dpi_for_window(hwnd: int) -> int | None:
    """Return effective DPI for the given HWND when supported by Windows."""
    if sys.platform != "win32" or hwnd <= 0:
        return None
    try:
        user32 = ctypes.windll.user32
        if hasattr(user32, "GetDpiForWindow"):
            dpi = int(user32.GetDpiForWindow(ctypes.c_void_p(hwnd)))
            return dpi if dpi > 0 else None
    except Exception:
        return None
    return None


def get_dpi_for_monitor(hmonitor: int) -> tuple[int, int] | None:
    """Return (dpi_x, dpi_y) for an HMONITOR handle."""
    if sys.platform != "win32" or not hmonitor:
        return None
    try:
        shcore = ctypes.windll.shcore
        if hasattr(shcore, "GetDpiForMonitor"):
            dpi_x = ctypes.c_uint()
            dpi_y = ctypes.c_uint()
            hr = shcore.GetDpiForMonitor(
                ctypes.c_void_p(hmonitor),
                MDT_EFFECTIVE_DPI,
                ctypes.byref(dpi_x),
                ctypes.byref(dpi_y),
            )
            if hr == 0 and dpi_x.value > 0 and dpi_y.value > 0:
                return (int(dpi_x.value), int(dpi_y.value))
    except Exception:
        return None
    return None
