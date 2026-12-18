"""Windows integration tests for real Win32 window enumeration."""

from __future__ import annotations

import os
import sys

import pytest

from isekai_bot.platform.windows.window_manager import WindowManager

pytestmark = [
    pytest.mark.windows,
    pytest.mark.integration,
    pytest.mark.skipif(sys.platform != "win32", reason="Requires Windows OS"),
]


def test_real_win32_enumeration_excludes_own_pid_and_reads_virtual_bounds() -> None:
    manager = WindowManager()
    windows = manager.list_windows()
    own_pid = os.getpid()

    assert all(w.identity.pid != own_pid for w in windows)
    v_left, v_top, v_width, v_height = manager.get_virtual_screen_bounds()
    assert v_width > 0
    assert v_height > 0
    assert isinstance(v_left, int) and isinstance(v_top, int)
