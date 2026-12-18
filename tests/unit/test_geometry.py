"""Unit tests for window geometry, negative coordinates, and virtual bounds."""

from __future__ import annotations

from datetime import datetime

import pytest

from isekai_bot.core.exceptions import CaptureGeometryError
from isekai_bot.platform.windows.window_models import (
    WindowGeometry,
    WindowIdentity,
    WindowInfo,
    WindowState,
)
from isekai_bot.vision.screen_capture import validate_capture_geometry


def _window_with_geometry(geom: WindowGeometry) -> WindowInfo:
    return WindowInfo(
        identity=WindowIdentity(hwnd=1, pid=100),
        title="Isekai: Waifu Overlord",
        geometry=geom,
        state=WindowState(is_visible=True, is_minimized=False, is_foreground=True),
        monitor=None,
        updated_at=datetime.now(),
    )


def test_valid_geometry_and_coordinate_conversions() -> None:
    geom = WindowGeometry(-1600, 100, 1280, 720, -1608, 69, 1296, 759)
    assert geom.is_valid_client_area()
    assert geom.as_mss_region() == {"left": -1600, "top": 100, "width": 1280, "height": 720}
    assert geom.client_to_screen(50, 25) == (-1550, 125)
    assert geom.screen_to_client(-1550, 125) == (50, 25)


@pytest.mark.parametrize(
    "width,height",
    [(0, 720), (1280, 0), (-10, 500), (0, 0)],
)
def test_invalid_client_dimensions_raise_geometry_error(width: int, height: int) -> None:
    geom = WindowGeometry(0, 0, width, height, 0, 0, width, height)
    assert not geom.is_valid_client_area()
    with pytest.raises(CaptureGeometryError):
        validate_capture_geometry(_window_with_geometry(geom))


def test_negative_coordinates_inside_virtual_desktop_succeed() -> None:
    geom = WindowGeometry(-1920, 0, 1280, 720, -1928, -31, 1296, 759)
    warning = validate_capture_geometry(
        _window_with_geometry(geom),
        virtual_bounds=(-1920, 0, 3840, 1080),
    )
    assert warning is None


def test_region_completely_outside_virtual_desktop_raises() -> None:
    geom = WindowGeometry(4000, 0, 1280, 720, 4000, 0, 1280, 720)
    with pytest.raises(CaptureGeometryError):
        validate_capture_geometry(
            _window_with_geometry(geom),
            virtual_bounds=(0, 0, 1920, 1080),
        )


def test_region_partially_outside_virtual_desktop_returns_warning() -> None:
    geom = WindowGeometry(1500, 100, 1280, 720, 1500, 100, 1280, 720)
    warning = validate_capture_geometry(
        _window_with_geometry(geom),
        virtual_bounds=(0, 0, 1920, 1080),
    )
    assert warning is not None
    assert "parcialmente fora" in warning


def test_geometry_equality_detects_move_and_resize() -> None:
    g1 = WindowGeometry(100, 100, 1280, 720, 92, 69, 1296, 759)
    g2 = WindowGeometry(200, 100, 1280, 720, 192, 69, 1296, 759)
    g3 = WindowGeometry(100, 100, 1600, 900, 92, 69, 1616, 939)
    assert g1 != g2
    assert g1 != g3
