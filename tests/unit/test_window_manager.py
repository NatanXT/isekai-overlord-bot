"""Unit tests for canonical game window identification and identity verification."""

from __future__ import annotations

from datetime import datetime

import pytest

from isekai_bot.core.exceptions import (
    WindowIdentityMismatchError,
    WindowUnavailableError,
)
from isekai_bot.platform.windows.window_manager import (
    WindowManager,
    find_game_candidates,
    normalize_title,
)
from isekai_bot.platform.windows.window_models import (
    WindowGeometry,
    WindowIdentity,
    WindowInfo,
    WindowState,
)


def _make_window(
    hwnd: int,
    pid: int,
    title: str,
    process_name: str | None = "IsekaiWaifuOverlord.exe",
    exe_path: str | None = r"C:\Steam\steamapps\common\Isekai\IsekaiWaifuOverlord.exe",
    class_name: str | None = "UnityWndClass",
    process_created_at: int | None = 133000000000000000,
    is_visible: bool = True,
    is_minimized: bool = False,
) -> WindowInfo:
    return WindowInfo(
        identity=WindowIdentity(
            hwnd=hwnd,
            pid=pid,
            process_name=process_name,
            title=title,
            executable_path=exe_path,
            class_name=class_name,
            process_created_at=process_created_at,
        ),
        title=title,
        geometry=WindowGeometry(100, 100, 1280, 720, 92, 69, 1296, 759),
        state=WindowState(is_visible=is_visible, is_minimized=is_minimized, is_foreground=True),
        monitor=None,
        updated_at=datetime.now(),
    )


class FakeWindowBackend:
    def __init__(self, windows: list[WindowInfo], missing_hwnds: set[int] | None = None) -> None:
        self._windows = {w.identity.hwnd: w for w in windows}
        self._missing = missing_hwnds or set()

    def enumerate_windows(self) -> list[WindowInfo]:
        return list(self._windows.values())

    def inspect_hwnd(self, hwnd: int) -> WindowInfo:
        if hwnd in self._missing or hwnd not in self._windows:
            raise WindowUnavailableError(f"HWND {hwnd} fechado.")
        return self._windows[hwnd]

    def get_virtual_screen_bounds(self) -> tuple[int, int, int, int]:
        return (0, 0, 1920, 1080)


def test_normalize_title_handles_case_punctuation_and_spaces() -> None:
    assert normalize_title("  Isekai:   Waifu   Overlord! ") == "isekai waifu overlord"
    assert normalize_title("IsekaiWaifuOverlord") == "isekaiwaifuoverlord"


def test_chrome_github_steam_ide_and_unknown_process_are_rejected() -> None:
    windows = [
        _make_window(
            10,
            100,
            "NatanXT/isekai-overlord-bot: Desktop automation...",
            process_name="chrome.exe",
            exe_path=r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        ),
        _make_window(
            11,
            101,
            "Isekai: Waifu Overlord - Steam",
            process_name="steamwebhelper.exe",
            exe_path=r"C:\Steam\steamwebhelper.exe",
        ),
        _make_window(
            12,
            102,
            "isekai-overlord-bot - Antigravity",
            process_name="antigravity.exe",
            exe_path=r"C:\Apps\antigravity.exe",
        ),
        _make_window(
            13,
            103,
            "Isekai: Waifu Overlord",
            process_name="notepad.exe",
            exe_path=r"C:\Windows\notepad.exe",
        ),
        _make_window(
            14,
            999,
            "Isekai Overlord Bot — R0.1.0-A.1",
            process_name="python.exe",
            exe_path=r"C:\Python312\python.exe",
        ),
        _make_window(
            15,
            1480,
            "IsekaiWaifuOverlord",
            process_name="isekaiwaifuoverlord.exe",  # case-insensitive
        ),
    ]

    candidates = find_game_candidates(
        windows=windows,
        excluded_pids={999},
        excluded_hwnds={14},
    )

    assert len(candidates) == 1
    assert candidates[0].window.identity.hwnd == 15
    assert candidates[0].match_score == 1.0
    assert candidates[0].is_validated_game is True


def test_find_candidates_returns_multiple_game_instances_sorted() -> None:
    windows = [
        _make_window(20, 201, "Custom Window Title"),
        _make_window(21, 202, "IsekaiWaifuOverlord"),
    ]

    candidates = find_game_candidates(windows=windows)

    assert [c.window.identity.hwnd for c in candidates] == [21, 20]


def test_find_candidates_returns_empty_when_only_non_game_windows_exist() -> None:
    windows = [
        _make_window(30, 300, "Isekai: Waifu Overlord - Google Chrome", process_name="chrome.exe"),
        _make_window(31, 301, "Unknown App", process_name=None, exe_path=None),
    ]
    assert find_game_candidates(windows=windows) == []


def test_refresh_window_detects_closed_window() -> None:
    win = _make_window(40, 400, "IsekaiWaifuOverlord")
    manager = WindowManager(backend=FakeWindowBackend([win], missing_hwnds={40}), own_pid=999)

    with pytest.raises(WindowUnavailableError):
        manager.refresh_window(win.identity)


def test_refresh_window_detects_pid_or_creation_time_reuse() -> None:
    expected = WindowIdentity(
        hwnd=50,
        pid=500,
        process_name="IsekaiWaifuOverlord.exe",
        process_created_at=1000,
    )
    reused_pid = _make_window(
        50, 9999, "Outra Janela", process_name="other.exe", process_created_at=2000
    )
    manager = WindowManager(backend=FakeWindowBackend([reused_pid]), own_pid=1)

    with pytest.raises(WindowIdentityMismatchError):
        manager.refresh_window(expected)

    same_pid_different_start = _make_window(
        50,
        500,
        "IsekaiWaifuOverlord",
        process_name="IsekaiWaifuOverlord.exe",
        process_created_at=9999,
    )
    manager2 = WindowManager(backend=FakeWindowBackend([same_pid_different_start]), own_pid=1)
    with pytest.raises(WindowIdentityMismatchError):
        manager2.refresh_window(expected)


def test_list_windows_excludes_own_hwnd_and_untitled() -> None:
    windows = [
        _make_window(60, 1, "Bot", process_name="python.exe"),
        _make_window(61, 2, "   ", process_name="bg.exe"),
        _make_window(62, 3, "IsekaiWaifuOverlord", process_name="IsekaiWaifuOverlord.exe"),
    ]
    manager = WindowManager(backend=FakeWindowBackend(windows), own_pid=1)
    manager.register_own_hwnd(60)

    listed = manager.list_windows()
    assert [w.identity.hwnd for w in listed] == [62]
