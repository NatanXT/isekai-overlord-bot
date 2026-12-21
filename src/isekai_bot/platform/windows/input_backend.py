"""Documented Windows SendInput mouse backend (disabled by default)."""

from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes

from isekai_bot.core.exceptions import SafetyGuardError

INPUT_MOUSE = 0
MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_VIRTUALDESK = 0x4000
MOUSEEVENTF_ABSOLUTE = 0x8000

SM_XVIRTUALSCREEN = 76
SM_YVIRTUALSCREEN = 77
SM_CXVIRTUALSCREEN = 78
SM_CYVIRTUALSCREEN = 79


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.POINTER(wintypes.ULONG)),
    ]


class _InputUnion(ctypes.Union):
    _fields_ = [("mi", _MOUSEINPUT)]


class _INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("union", _InputUnion)]


def compute_absolute_virtual_coords(
    screen_x: int,
    screen_y: int,
    v_left: int,
    v_top: int,
    v_width: int,
    v_height: int,
) -> tuple[int, int]:
    """Normalize physical screen coordinates to Windows 0..65535 virtual desktop space."""
    if v_width <= 1 or v_height <= 1:
        raise SafetyGuardError("Dimensões inválidas da área virtual para conversão de entrada.")
    norm_x = int(round(((screen_x - v_left) * 65535) / (v_width - 1)))
    norm_y = int(round(((screen_y - v_top) * 65535) / (v_height - 1)))
    norm_x = max(0, min(65535, norm_x))
    norm_y = max(0, min(65535, norm_y))
    return (norm_x, norm_y)


class WindowsInputBackend:
    """Conventional Windows SendInput mouse backend (requires explicit enablement)."""

    is_simulation: bool = False

    def __init__(self, enabled: bool = False) -> None:
        self._enabled = enabled

    @property
    def enabled(self) -> bool:
        return self._enabled

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = bool(enabled)

    def click_at(self, screen_x: int, screen_y: int) -> None:
        if not self._enabled:
            raise SafetyGuardError(
                "WindowsInputBackend está desabilitado por padrão; autorização explícita necessária."
            )
        if sys.platform != "win32":
            raise SafetyGuardError("WindowsInputBackend disponível apenas no Windows.")

        user32 = ctypes.windll.user32
        v_left = int(user32.GetSystemMetrics(SM_XVIRTUALSCREEN))
        v_top = int(user32.GetSystemMetrics(SM_YVIRTUALSCREEN))
        v_width = int(user32.GetSystemMetrics(SM_CXVIRTUALSCREEN))
        v_height = int(user32.GetSystemMetrics(SM_CYVIRTUALSCREEN))
        abs_x, abs_y = compute_absolute_virtual_coords(
            screen_x, screen_y, v_left, v_top, v_width, v_height
        )

        extra = ctypes.pointer(wintypes.ULONG(0))
        move_flags = MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK
        events = (_INPUT * 3)(
            _INPUT(
                type=INPUT_MOUSE,
                union=_InputUnion(
                    mi=_MOUSEINPUT(
                        dx=abs_x,
                        dy=abs_y,
                        mouseData=0,
                        dwFlags=move_flags,
                        time=0,
                        dwExtraInfo=extra,
                    )
                ),
            ),
            _INPUT(
                type=INPUT_MOUSE,
                union=_InputUnion(
                    mi=_MOUSEINPUT(
                        dx=0,
                        dy=0,
                        mouseData=0,
                        dwFlags=MOUSEEVENTF_LEFTDOWN,
                        time=0,
                        dwExtraInfo=extra,
                    )
                ),
            ),
            _INPUT(
                type=INPUT_MOUSE,
                union=_InputUnion(
                    mi=_MOUSEINPUT(
                        dx=0,
                        dy=0,
                        mouseData=0,
                        dwFlags=MOUSEEVENTF_LEFTUP,
                        time=0,
                        dwExtraInfo=extra,
                    )
                ),
            ),
        )
        sent = int(user32.SendInput(3, ctypes.byref(events), ctypes.sizeof(_INPUT)))
        if sent != 3:
            if sent == 2:
                release = _INPUT(
                    type=INPUT_MOUSE,
                    union=_InputUnion(
                        mi=_MOUSEINPUT(
                            dx=0,
                            dy=0,
                            mouseData=0,
                            dwFlags=MOUSEEVENTF_LEFTUP,
                            time=0,
                            dwExtraInfo=extra,
                        )
                    ),
                )
                user32.SendInput(1, ctypes.byref(release), ctypes.sizeof(_INPUT))
            raise SafetyGuardError(f"SendInput enviou apenas {sent}/3 eventos de entrada.")
