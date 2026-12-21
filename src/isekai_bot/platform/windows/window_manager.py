"""Windows top-level window discovery, canonical game matching, and identity tracking."""

from __future__ import annotations

import ctypes
import logging
import os
import re
import sys
import unicodedata
from collections.abc import Sequence
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import Protocol

from isekai_bot.core.exceptions import (
    WindowIdentityMismatchError,
    WindowUnavailableError,
)
from isekai_bot.platform.windows.dpi import dpi_to_scale_percent, get_dpi_for_monitor
from isekai_bot.platform.windows.window_models import (
    MonitorInfo,
    WindowCandidate,
    WindowGeometry,
    WindowIdentity,
    WindowInfo,
    WindowState,
)

logger = logging.getLogger(__name__)

PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
SM_XVIRTUALSCREEN = 76
SM_YVIRTUALSCREEN = 77
SM_CXVIRTUALSCREEN = 78
SM_CYVIRTUALSCREEN = 79
MONITOR_DEFAULTTONEAREST = 2

DEFAULT_EXPECTED_PROCESS_NAMES: tuple[str, ...] = ("IsekaiWaifuOverlord.exe",)
DEFAULT_EXPECTED_TITLES: tuple[str, ...] = (
    "IsekaiWaifuOverlord",
    "Isekai: Waifu Overlord",
    "Isekai Waifu Overlord",
)

KNOWN_NON_GAME_PROCESSES: frozenset[str] = frozenset(
    {
        "steam.exe",
        "steamwebhelper.exe",
        "gameoverlayui.exe",
        "chrome.exe",
        "msedge.exe",
        "firefox.exe",
        "opera.exe",
        "brave.exe",
        "vivaldi.exe",
        "code.exe",
        "cursor.exe",
        "pycharm64.exe",
        "devenv.exe",
        "antigravity.exe",
        "windowsterminal.exe",
        "powershell.exe",
        "pwsh.exe",
        "cmd.exe",
        "explorer.exe",
        "discord.exe",
    }
)

_NON_ALNUM_RE = re.compile(r"[^a-z0-9\s]+")
_MULTI_SPACE_RE = re.compile(r"\s+")


class _FileTime(ctypes.Structure):
    _fields_ = [("dwLowDateTime", ctypes.c_uint32), ("dwHighDateTime", ctypes.c_uint32)]


def normalize_title(title: str) -> str:
    """Normalize window titles for resilient case/punctuation/separator matching."""
    decomposed = unicodedata.normalize("NFKD", title)
    ascii_only = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    lowered = ascii_only.lower()
    cleaned = _NON_ALNUM_RE.sub(" ", lowered)
    return _MULTI_SPACE_RE.sub(" ", cleaned).strip()


def _compact_title(title: str) -> str:
    """Remove all spaces after normalization to match 'IsekaiWaifuOverlord' and 'Isekai Waifu Overlord'."""
    return normalize_title(title).replace(" ", "")


def is_excluded_window(
    window: WindowInfo,
    excluded_pids: set[int] | None = None,
    excluded_processes: Sequence[str] | None = None,
    excluded_hwnds: set[int] | None = None,
) -> bool:
    """Return True if the window belongs to the bot itself or an explicitly excluded process."""
    if excluded_hwnds and window.identity.hwnd in excluded_hwnds:
        return True
    if excluded_pids and window.identity.pid in excluded_pids:
        return True

    proc_name = (window.identity.process_name or "").strip().lower()
    extra_excluded = {p.strip().lower() for p in (excluded_processes or ()) if p.strip()}
    if proc_name and (proc_name in extra_excluded or proc_name in KNOWN_NON_GAME_PROCESSES):
        return True

    return normalize_title(window.title) == "steam" and proc_name in {
        "steam.exe",
        "steamwebhelper.exe",
        "",
    }


def is_expected_process(window: WindowInfo, expected_process_names: Sequence[str]) -> bool:
    """Check case-insensitive match against expected game executable names."""
    proc_name = (window.identity.process_name or "").strip().lower()
    if not proc_name:
        return False
    expected = {name.strip().lower() for name in expected_process_names if name.strip()}
    return proc_name in expected


def matches_expected_title(window_title: str, expected_titles: Sequence[str]) -> tuple[bool, str]:
    """Check whether window_title matches one of the configured canonical game titles."""
    norm_win = normalize_title(window_title)
    compact_win = _compact_title(window_title)
    if not norm_win:
        return (False, "")

    for candidate in expected_titles:
        norm_target = normalize_title(candidate)
        compact_target = _compact_title(candidate)
        if not norm_target:
            continue
        if norm_win == norm_target or compact_win == compact_target:
            return (True, f"Título exato compatível: '{candidate}'")
        if compact_target and compact_win.startswith(compact_target):
            return (True, f"Título compatível: '{candidate}'")

    return (False, "")


def score_window_candidate(
    window: WindowInfo,
    expected_process_names: Sequence[str],
    expected_titles: Sequence[str],
) -> tuple[float, str]:
    """Hierarchically score a window using positive executable identity first."""
    if not is_expected_process(window, expected_process_names):
        return (0.0, "")

    title_ok, title_reason = matches_expected_title(window.title, expected_titles)
    if title_ok:
        return (1.0, f"Executável canônico ({window.identity.process_name}) + {title_reason}")

    if window.title.strip():
        return (
            0.9,
            f"Executável canônico ({window.identity.process_name}) com título '{window.title.strip()}'",
        )

    return (0.0, "")


def find_game_candidates(
    windows: Sequence[WindowInfo],
    target_titles: Sequence[str] | None = None,
    expected_process_names: Sequence[str] | None = None,
    excluded_pids: set[int] | None = None,
    excluded_processes: Sequence[str] | None = None,
    excluded_hwnds: set[int] | None = None,
) -> list[WindowCandidate]:
    """Filter and rank validated game windows using canonical executable + title criteria."""
    proc_targets = expected_process_names or DEFAULT_EXPECTED_PROCESS_NAMES
    title_targets = target_titles or DEFAULT_EXPECTED_TITLES

    candidates: list[WindowCandidate] = []
    for window in windows:
        if not window.state.is_visible:
            continue
        if is_excluded_window(
            window,
            excluded_pids=excluded_pids,
            excluded_processes=excluded_processes,
            excluded_hwnds=excluded_hwnds,
        ):
            continue
        score, reason = score_window_candidate(window, proc_targets, title_targets)
        if score > 0.0:
            candidates.append(
                WindowCandidate(
                    window=window,
                    match_score=score,
                    match_reason=reason,
                    is_validated_game=True,
                )
            )

    candidates.sort(key=lambda item: (-item.match_score, item.window.title.lower()))
    return candidates


class WindowBackendProtocol(Protocol):
    """Abstraction over Win32 window enumeration for testability."""

    def enumerate_windows(self) -> list[WindowInfo]: ...

    def inspect_hwnd(self, hwnd: int) -> WindowInfo: ...

    def get_virtual_screen_bounds(self) -> tuple[int, int, int, int]: ...


class Win32WindowBackend:
    """Public Win32 API implementation using pywin32 and ctypes."""

    def __init__(self) -> None:
        if sys.platform != "win32":
            raise RuntimeError("Win32WindowBackend suportado apenas em Windows.")
        import win32api
        import win32con
        import win32gui
        import win32process

        self._win32api = win32api
        self._win32con = win32con
        self._win32gui = win32gui
        self._win32process = win32process

    def _query_process_metadata(self, pid: int) -> tuple[str | None, str | None, int | None]:
        """Query executable path, process name, and creation timestamp with minimal privileges."""
        if pid <= 0:
            return (None, None, None)

        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return (None, None, None)

        exe_path: str | None = None
        proc_name: str | None = None
        created_at: int | None = None

        try:
            buf_size = ctypes.c_ulong(1024)
            buffer = ctypes.create_unicode_buffer(buf_size.value)
            if kernel32.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(buf_size)):
                exe_path = buffer.value
                proc_name = Path(exe_path).name

            ft_create = _FileTime()
            ft_exit = _FileTime()
            ft_kernel = _FileTime()
            ft_user = _FileTime()
            if kernel32.GetProcessTimes(
                handle,
                ctypes.byref(ft_create),
                ctypes.byref(ft_exit),
                ctypes.byref(ft_kernel),
                ctypes.byref(ft_user),
            ):
                created_at = (ft_create.dwHighDateTime << 32) | ft_create.dwLowDateTime
        except Exception as exc:
            logger.debug("Falha parcial ao consultar metadados do PID=%s: %s", pid, exc)
        finally:
            kernel32.CloseHandle(handle)

        return (proc_name, exe_path, created_at)

    def _get_monitor_info(self, hwnd: int) -> MonitorInfo | None:
        try:
            hmonitor = self._win32api.MonitorFromWindow(hwnd, MONITOR_DEFAULTTONEAREST)
            raw_info = self._win32api.GetMonitorInfo(hmonitor)
            left, top, right, bottom = raw_info["Monitor"]
            flags = raw_info.get("Flags", 0)
            dpi_pair = get_dpi_for_monitor(int(hmonitor))
            dpi_x = dpi_pair[0] if dpi_pair else None
            dpi_y = dpi_pair[1] if dpi_pair else None
            return MonitorInfo(
                name=str(raw_info.get("Device", "Monitor")),
                left=int(left),
                top=int(top),
                right=int(right),
                bottom=int(bottom),
                width=int(right - left),
                height=int(bottom - top),
                is_primary=bool(flags & 1),
                dpi_x=dpi_x,
                dpi_y=dpi_y,
                scale_percent=dpi_to_scale_percent(dpi_x),
            )
        except Exception:
            return None

    def inspect_hwnd(self, hwnd: int) -> WindowInfo:
        if not self._win32gui.IsWindow(hwnd):
            raise WindowUnavailableError(f"Janela HWND={hwnd} não existe mais.")

        title = self._win32gui.GetWindowText(hwnd) or ""
        class_name = self._win32gui.GetClassName(hwnd) or None
        is_visible = bool(self._win32gui.IsWindowVisible(hwnd))
        is_minimized = bool(self._win32gui.IsIconic(hwnd))
        foreground_hwnd = self._win32gui.GetForegroundWindow()
        is_foreground = foreground_hwnd == hwnd

        _, pid = self._win32process.GetWindowThreadProcessId(hwnd)
        proc_name, exe_path, created_at = self._query_process_metadata(pid)

        win_left, win_top, win_right, win_bottom = self._win32gui.GetWindowRect(hwnd)
        c_left, c_top, c_right, c_bottom = self._win32gui.GetClientRect(hwnd)
        client_screen_left, client_screen_top = self._win32gui.ClientToScreen(hwnd, (0, 0))

        geometry = WindowGeometry(
            client_left=int(client_screen_left),
            client_top=int(client_screen_top),
            client_width=max(0, int(c_right - c_left)),
            client_height=max(0, int(c_bottom - c_top)),
            window_left=int(win_left),
            window_top=int(win_top),
            window_width=max(0, int(win_right - win_left)),
            window_height=max(0, int(win_bottom - win_top)),
        )

        return WindowInfo(
            identity=WindowIdentity(
                hwnd=int(hwnd),
                pid=int(pid),
                process_name=proc_name,
                title=title,
                executable_path=exe_path,
                class_name=class_name,
                process_created_at=created_at,
            ),
            title=title,
            geometry=geometry,
            state=WindowState(
                is_visible=is_visible,
                is_minimized=is_minimized,
                is_foreground=is_foreground,
                is_valid=True,
            ),
            monitor=self._get_monitor_info(hwnd),
            updated_at=datetime.now(),
        )

    def enumerate_windows(self) -> list[WindowInfo]:
        hwnds: list[int] = []

        def _enum_callback(hwnd: int, _extra: object) -> bool:
            if self._win32gui.IsWindowVisible(hwnd):
                hwnds.append(hwnd)
            return True

        self._win32gui.EnumWindows(_enum_callback, None)

        windows: list[WindowInfo] = []
        for hwnd in hwnds:
            try:
                windows.append(self.inspect_hwnd(hwnd))
            except Exception as exc:
                logger.debug("Ignorando HWND=%s durante enumeração: %s", hwnd, exc)
        return windows

    def get_virtual_screen_bounds(self) -> tuple[int, int, int, int]:
        left = int(self._win32api.GetSystemMetrics(SM_XVIRTUALSCREEN))
        top = int(self._win32api.GetSystemMetrics(SM_YVIRTUALSCREEN))
        width = int(self._win32api.GetSystemMetrics(SM_CXVIRTUALSCREEN))
        height = int(self._win32api.GetSystemMetrics(SM_CYVIRTUALSCREEN))
        return (left, top, width, height)


class WindowManager:
    """High-level window discovery, canonical game matching, and identity validation."""

    def __init__(
        self,
        backend: WindowBackendProtocol | None = None,
        own_pid: int | None = None,
    ) -> None:
        self._backend = backend if backend is not None else Win32WindowBackend()
        self._own_pid = own_pid if own_pid is not None else os.getpid()
        self._own_hwnds: set[int] = set()

    def register_own_hwnd(self, hwnd: int) -> None:
        """Exclude the bot's own window handle from game suggestions."""
        if hwnd > 0:
            self._own_hwnds.add(hwnd)

    def list_windows(
        self,
        include_untitled: bool = False,
        excluded_processes: Sequence[str] | None = None,
    ) -> list[WindowInfo]:
        """List visible top-level windows excluding the bot's own process/window."""
        raw_windows = self._backend.enumerate_windows()
        filtered: list[WindowInfo] = []
        for win in raw_windows:
            if not include_untitled and not win.title.strip():
                continue
            if win.identity.hwnd in self._own_hwnds or win.identity.pid == self._own_pid:
                continue
            if excluded_processes:
                proc_name = (win.identity.process_name or "").strip().lower()
                extra = {p.strip().lower() for p in excluded_processes if p.strip()}
                if proc_name and proc_name in extra:
                    continue
            filtered.append(win)
        filtered.sort(key=lambda item: item.title.lower())
        return filtered

    def detect_candidates(
        self,
        target_titles: Sequence[str] | None = None,
        expected_process_names: Sequence[str] | None = None,
        excluded_processes: Sequence[str] | None = None,
    ) -> list[WindowCandidate]:
        """Find validated game windows using canonical executable and title criteria."""
        windows = self._backend.enumerate_windows()
        return find_game_candidates(
            windows=windows,
            target_titles=target_titles,
            expected_process_names=expected_process_names,
            excluded_pids={self._own_pid},
            excluded_processes=excluded_processes,
            excluded_hwnds=self._own_hwnds,
        )

    def is_validated_game_window(
        self,
        window: WindowInfo,
        expected_process_names: Sequence[str] | None = None,
        expected_titles: Sequence[str] | None = None,
    ) -> bool:
        """Return True only if window satisfies canonical game executable identity."""
        if is_excluded_window(
            window,
            excluded_pids={self._own_pid},
            excluded_hwnds=self._own_hwnds,
        ):
            return False
        score, _ = score_window_candidate(
            window,
            expected_process_names or DEFAULT_EXPECTED_PROCESS_NAMES,
            expected_titles or DEFAULT_EXPECTED_TITLES,
        )
        return score > 0.0

    def refresh_window(self, identity: WindowIdentity) -> WindowInfo:
        """Re-inspect a tracked window and verify its composite identity has not changed."""
        current = self._backend.inspect_hwnd(identity.hwnd)
        self.verify_identity(identity, current)
        if identity.session_id and current.identity.session_id != identity.session_id:
            current = replace(
                current,
                identity=replace(current.identity, session_id=identity.session_id),
            )
        return current

    @staticmethod
    def verify_identity(expected: WindowIdentity, current: WindowInfo) -> None:
        """Ensure HWND/PID were not reassigned to another process or window class."""
        if expected.hwnd != current.identity.hwnd:
            raise WindowIdentityMismatchError("HWND divergente para a janela monitorada.")
        if expected.pid != current.identity.pid:
            raise WindowIdentityMismatchError(
                f"PID alterado para HWND={expected.hwnd}: esperado {expected.pid}, obtido {current.identity.pid}."
            )
        if (
            expected.process_created_at is not None
            and current.identity.process_created_at is not None
            and expected.process_created_at != current.identity.process_created_at
        ):
            raise WindowIdentityMismatchError(
                "Horário de criação do processo diverge (PID reutilizado)."
            )
        if (
            expected.process_name
            and current.identity.process_name
            and expected.process_name.lower() != current.identity.process_name.lower()
        ):
            raise WindowIdentityMismatchError("Nome do processo associado ao HWND foi alterado.")
        if (
            expected.executable_path
            and current.identity.executable_path
            and expected.executable_path.lower() != current.identity.executable_path.lower()
        ):
            raise WindowIdentityMismatchError("Executável associado ao HWND foi alterado.")
        if (
            expected.class_name
            and current.identity.class_name
            and expected.class_name != current.identity.class_name
        ):
            raise WindowIdentityMismatchError("Classe da janela associada ao HWND foi alterado.")

    def get_virtual_screen_bounds(self) -> tuple[int, int, int, int]:
        """Return (left, top, width, height) of the Windows virtual desktop."""
        return self._backend.get_virtual_screen_bounds()

    def is_point_in_target_window(self, screen_x: int, screen_y: int, expected_hwnd: int) -> bool:
        """Verify that the top-level window at (screen_x, screen_y) is expected_hwnd (not occluded)."""
        if sys.platform != "win32":
            return True
        try:
            import win32con
            import win32gui

            hwnd_at_point = win32gui.WindowFromPoint((int(screen_x), int(screen_y)))
            if not hwnd_at_point:
                return False
            root_hwnd = win32gui.GetAncestor(hwnd_at_point, win32con.GA_ROOT)
            return int(root_hwnd or hwnd_at_point) == int(expected_hwnd)
        except Exception as exc:
            logger.debug("Falha ao verificar WindowFromPoint(%s, %s): %s", screen_x, screen_y, exc)
            return False
