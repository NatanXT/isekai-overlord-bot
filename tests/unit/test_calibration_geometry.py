"""Unit tests for calibration viewport geometry, coordinate conversion, and BGR cropping."""

from __future__ import annotations

import numpy as np
import pytest

from isekai_bot.vision.calibration.geometry import (
    ViewportTransform,
    compute_normalized_roi,
    crop_bgr_region,
    project_normalized_roi,
    validate_roi_bounds,
)
from isekai_bot.vision.calibration.models import RegionOfInterest


def test_bidirectional_conversion_with_letterboxing_zoom_and_pan() -> None:
    # 1000x500 image inside 500x500 canvas -> base_scale = 0.5, letterboxed vertically (top=125)
    tf = ViewportTransform(image_width=1000, image_height=500, canvas_width=500, canvas_height=500)
    assert tf.base_scale == pytest.approx(0.5)
    assert tf.offset_x == pytest.approx(0.0)
    assert tf.offset_y == pytest.approx(125.0)

    cx, cy = tf.image_to_canvas(200, 100)
    assert (cx, cy) == pytest.approx((100.0, 175.0))
    ix, iy = tf.canvas_to_image(cx, cy)
    assert (ix, iy) == pytest.approx((200.0, 100.0))

    # Zoom 2.0 + pan (20, -10)
    tf_zoom = ViewportTransform(1000, 500, 500, 500, zoom=2.0, pan_x=20.0, pan_y=-10.0)
    zx, zy = tf_zoom.image_to_canvas(500, 250)
    assert tf_zoom.canvas_to_image(zx, zy) == pytest.approx((500.0, 250.0))


def test_inverted_drag_and_out_of_bounds_clamping() -> None:
    tf = ViewportTransform(image_width=800, image_height=600, canvas_width=800, canvas_height=600)
    x, y, w, h = tf.canvas_rect_to_roi_bounds(500.4, 400.8, -20.0, -10.0)
    assert x == 0
    assert y == 0
    assert w == 501
    assert h == 401


def test_empty_or_invalid_roi_raises() -> None:
    with pytest.raises(ValueError):
        validate_roi_bounds(0, 0, 0, 10, 100, 100)
    with pytest.raises(ValueError):
        validate_roi_bounds(-1, 0, 10, 10, 100, 100)
    with pytest.raises(ValueError):
        validate_roi_bounds(95, 0, 10, 10, 100, 100)


def test_crop_preserves_exact_original_bgr_pixels_independent_of_zoom() -> None:
    img = np.zeros((100, 200, 3), dtype=np.uint8)
    img[20:40, 50:90] = [12, 34, 56]

    crop = crop_bgr_region(img, 50, 20, 40, 20)
    assert crop.shape == (20, 40, 3)
    assert np.all(crop == np.array([12, 34, 56], dtype=np.uint8))


def test_normalized_roi_and_manual_projection() -> None:
    nx, ny, nw, nh = compute_normalized_roi(100, 50, 200, 100, 1000, 500)
    assert (nx, ny, nw, nh) == pytest.approx((0.1, 0.1, 0.2, 0.2))

    roi = RegionOfInterest(
        roi_id="r1",
        element_id="forge.auto_button",
        profile_id="p1",
        x=100,
        y=50,
        width=200,
        height=100,
        normalized_x=nx,
        normalized_y=ny,
        normalized_width=nw,
        normalized_height=nh,
        reference_width=1000,
        reference_height=500,
        source_capture_id=None,
        created_at="",
        updated_at="",
    )
    assert project_normalized_roi(roi, 2000, 1000) == (200, 100, 400, 200)
