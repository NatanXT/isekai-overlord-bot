"""Unit tests for screen capture service, channel formats, and PNG saving."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from isekai_bot.core.exceptions import (
    CaptureBackendError,
    WindowMinimizedError,
    WindowUnavailableError,
)
from isekai_bot.platform.windows.window_manager import WindowManager
from isekai_bot.platform.windows.window_models import (
    WindowGeometry,
    WindowIdentity,
    WindowInfo,
    WindowState,
)
from isekai_bot.vision.image_models import CaptureStatus
from isekai_bot.vision.screen_capture import ScreenCaptureService, bgra_to_bgr


class FakeBackend:
    def __init__(
        self, window: WindowInfo | None, bounds: tuple[int, int, int, int] = (0, 0, 1920, 1080)
    ) -> None:
        self._window = window
        self._bounds = bounds

    def enumerate_windows(self) -> list[WindowInfo]:
        return [self._window] if self._window else []

    def inspect_hwnd(self, _hwnd: int) -> WindowInfo:
        if self._window is None:
            raise WindowUnavailableError("Janela indisponível.")
        return self._window

    def get_virtual_screen_bounds(self) -> tuple[int, int, int, int]:
        return self._bounds


class FakeMssBackend:
    def __init__(self, frame: np.ndarray | None = None, fail: bool = False) -> None:
        self._frame = frame
        self._fail = fail

    def grab_bgra(self, _region: dict[str, int]) -> np.ndarray:
        if self._fail or self._frame is None:
            raise CaptureBackendError("Falha simulada no MSS.")
        return self._frame


def _make_window(minimized: bool = False, visible: bool = True) -> WindowInfo:
    return WindowInfo(
        identity=WindowIdentity(hwnd=100, pid=200, process_name="game.exe"),
        title="Isekai: Waifu Overlord",
        geometry=WindowGeometry(10, 20, 64, 48, 0, 0, 80, 80),
        state=WindowState(is_visible=visible, is_minimized=minimized, is_foreground=True),
        monitor=None,
        updated_at=datetime.now(),
    )


def test_bgra_to_bgr_converts_channels_correctly() -> None:
    bgra = np.zeros((2, 2, 4), dtype=np.uint8)
    bgra[:, :] = [10, 20, 30, 255]  # B=10, G=20, R=30, A=255
    bgr = bgra_to_bgr(bgra)
    assert bgr.shape == (2, 2, 3)
    assert tuple(bgr[0, 0]) == (10, 20, 30)


def test_capture_window_succeeds_and_preserves_resolution(tmp_path: Path) -> None:
    win = _make_window()
    frame = np.zeros((48, 64, 4), dtype=np.uint8)
    frame[:, :] = [255, 0, 0, 255]  # Pure Blue in BGRA

    wm = WindowManager(backend=FakeBackend(win), own_pid=999)
    service = ScreenCaptureService(backend=FakeMssBackend(frame=frame))

    result = service.capture_window(wm, win.identity)

    assert result.status == CaptureStatus.SUCCESS
    assert result.is_success
    assert result.width == 64
    assert result.height == 48
    assert result.image_bgr is not None
    assert result.image_bgr.shape == (48, 64, 3)

    rgb = result.to_rgb_array()
    assert tuple(rgb[0, 0]) == (0, 0, 255)  # Blue in RGB

    saved_1 = service.save_capture_png(result, tmp_path)
    saved_2 = service.save_capture_png(result, tmp_path)
    assert saved_1.exists()
    assert saved_2.exists()
    assert saved_1 != saved_2
    assert saved_1.name.endswith("_001.png")
    assert saved_2.name.endswith("_002.png")

    with Image.open(saved_1) as img:
        assert img.size == (64, 48)


def test_capture_window_rejects_minimized_window() -> None:
    win = _make_window(minimized=True)
    wm = WindowManager(backend=FakeBackend(win), own_pid=999)
    service = ScreenCaptureService(
        backend=FakeMssBackend(frame=np.zeros((48, 64, 4), dtype=np.uint8))
    )

    with pytest.raises(WindowMinimizedError):
        service.capture_window(wm, win.identity)


def test_capture_window_rejects_unavailable_window() -> None:
    identity = WindowIdentity(hwnd=100, pid=200)
    wm = WindowManager(backend=FakeBackend(None), own_pid=999)
    service = ScreenCaptureService(
        backend=FakeMssBackend(frame=np.zeros((48, 64, 4), dtype=np.uint8))
    )

    with pytest.raises(WindowUnavailableError):
        service.capture_window(wm, identity)


def test_capture_window_propagates_backend_failure() -> None:
    win = _make_window()
    wm = WindowManager(backend=FakeBackend(win), own_pid=999)
    service = ScreenCaptureService(backend=FakeMssBackend(fail=True))

    with pytest.raises(CaptureBackendError):
        service.capture_window(wm, win.identity)
