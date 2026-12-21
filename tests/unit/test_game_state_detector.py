"""Unit tests for GameStateDetector across forge and comparison states."""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

from isekai_bot.core.paths import AppPaths, ensure_directories, resolve_app_paths
from isekai_bot.vision.calibration.calibration_service import (
    CalibrationService,
    compute_image_source_id,
)
from isekai_bot.vision.recognition.game_state_detector import GameStateDetector
from isekai_bot.vision.recognition.models import ArrowClassification, GameScreenState
from isekai_bot.vision.recognition.recognition_service import RecognitionService


def _make_paths(root: Path) -> AppPaths:
    paths = resolve_app_paths(bootstrap_dir=root / "bootstrap", data_root=root / "data")
    ensure_directories(paths)
    return paths


def _patch(seed: int, w: int = 60, h: int = 28) -> np.ndarray:
    return np.random.default_rng(seed).integers(40, 230, size=(h, w, 3), dtype=np.uint8)


def test_game_state_detector_identifies_forge_and_comparison_upgrade(tmp_path: Path) -> None:
    paths = _make_paths(tmp_path)
    cal = CalibrationService(paths)
    profile = cal.create_profile("GameState", "", None)
    profile.client_width = 480
    profile.client_height = 320

    # Build synthetic calibration frames
    idle_img = np.full((320, 480, 3), 20, dtype=np.uint8)
    auto_patch = _patch(1)
    idle_img[240:268, 200:260] = auto_patch
    cal.save_new_reference(
        profile, "forge.auto_button", idle_img, 200, 240, 60, 28, compute_image_source_id(idle_img)
    )

    comp_img = np.full((320, 480, 3), 20, dtype=np.uint8)
    equip_patch = _patch(2)
    sell_patch = _patch(3)
    comp_img[240:268, 100:160] = equip_patch
    comp_img[240:268, 300:360] = sell_patch
    # Draw green up arrow in indicator region (210, 80, 40, 40)
    pts = np.array([[230, 85], [216, 115], [244, 115]], dtype=np.int32)
    cv2.fillPoly(comp_img, [pts], (30, 220, 30))

    cal.save_new_reference(
        profile,
        "equipment.equip_button",
        comp_img,
        100,
        240,
        60,
        28,
        compute_image_source_id(comp_img),
    )
    cal.save_new_reference(
        profile,
        "equipment.sell_button",
        comp_img,
        300,
        240,
        60,
        28,
        compute_image_source_id(comp_img),
    )
    cal.save_new_reference(
        profile,
        "equipment.comparison_indicator_region",
        comp_img,
        210,
        80,
        40,
        40,
        compute_image_source_id(comp_img),
    )

    detector = GameStateDetector(RecognitionService(paths.calibration_templates_dir))

    snap_idle = detector.detect_state(idle_img, profile)
    assert snap_idle.state == GameScreenState.FORGE_IDLE

    snap_comp = detector.detect_state(comp_img, profile)
    assert snap_comp.state == GameScreenState.EQUIPMENT_COMPARISON
    assert snap_comp.indicator_result is not None
    assert snap_comp.indicator_result.classification == ArrowClassification.UPGRADE

    blank = np.full((320, 480, 3), 15, dtype=np.uint8)
    snap_unknown = detector.detect_state(blank, profile)
    assert snap_unknown.state == GameScreenState.UNKNOWN
