"""Unit tests for RecognitionService (v2 references, negative samples, cache, readiness)."""

from __future__ import annotations

from pathlib import Path

import numpy as np

from isekai_bot.core.paths import AppPaths, ensure_directories, resolve_app_paths
from isekai_bot.vision.calibration.calibration_service import (
    CalibrationService,
    compute_image_source_id,
)
from isekai_bot.vision.calibration.models import SamplePolarity
from isekai_bot.vision.recognition.models import RecognitionStatus
from isekai_bot.vision.recognition.recognition_service import RecognitionService


def _make_paths(root: Path) -> AppPaths:
    paths = resolve_app_paths(bootstrap_dir=root / "bootstrap", data_root=root / "data")
    ensure_directories(paths)
    return paths


def _scene_with_button(seed: int = 11) -> tuple[np.ndarray, tuple[int, int, int, int]]:
    rng = np.random.default_rng(seed)
    img = np.full((300, 400, 3), 25, dtype=np.uint8)
    patch = rng.integers(50, 230, size=(36, 80, 3), dtype=np.uint8)
    img[100:136, 150:230] = patch
    return img, (150, 100, 80, 36)


def test_recognition_service_detects_and_rejects_incompatible_resolution(tmp_path: Path) -> None:
    paths = _make_paths(tmp_path)
    cal = CalibrationService(paths)
    profile = cal.create_profile("Main", "", None)
    profile.client_width = 400
    profile.client_height = 300
    cal.profiles_repo.save(profile)

    scene, (x, y, w, h) = _scene_with_button()
    cal.save_new_reference(
        profile=profile,
        element_id="forge.auto_button",
        image_bgr=scene,
        x=x,
        y=y,
        width=w,
        height=h,
        source_image_id=compute_image_source_id(scene),
    )

    rec = RecognitionService(templates_dir=paths.calibration_templates_dir)
    res = rec.recognize_element(scene, profile, "forge.auto_button")
    assert res.status == RecognitionStatus.DETECTED
    assert res.detected_box is not None
    assert (res.detected_box.x, res.detected_box.y) == (x, y)

    wrong_res_scene = np.zeros((480, 640, 3), dtype=np.uint8)
    incompat = rec.recognize_element(wrong_res_scene, profile, "forge.auto_button")
    assert incompat.status == RecognitionStatus.INCOMPATIBLE

    uncal = rec.recognize_element(scene, profile, "forge.start_button")
    assert uncal.status == RecognitionStatus.NOT_CALIBRATED

    readiness = rec.inspect_profile_readiness(profile)
    assert "forge.auto_button" in readiness.ready_elements
    assert "forge.start_button" in readiness.missing_elements
    assert readiness.is_mvp_ready is False


def test_recognition_service_excludes_disabled_and_handles_negative_sample(tmp_path: Path) -> None:
    paths = _make_paths(tmp_path)
    cal = CalibrationService(paths)
    profile = cal.create_profile("NegTest", "", None)
    profile.client_width = 400
    profile.client_height = 300

    scene, (x, y, w, h) = _scene_with_button(22)
    pos_ref = cal.save_new_reference(
        profile=profile,
        element_id="forge.auto_button",
        image_bgr=scene,
        x=x,
        y=y,
        width=w,
        height=h,
        source_image_id=compute_image_source_id(scene),
        polarity=SamplePolarity.POSITIVE,
    )
    # Identical negative sample creates direct conflict -> AMBIGUOUS
    cal.save_new_reference(
        profile=profile,
        element_id="forge.auto_button",
        image_bgr=scene,
        x=x,
        y=y,
        width=w,
        height=h,
        source_image_id=compute_image_source_id(scene),
        polarity=SamplePolarity.NEGATIVE,
    )

    rec = RecognitionService(templates_dir=paths.calibration_templates_dir)
    res = rec.recognize_element(scene, profile, "forge.auto_button")
    assert res.status == RecognitionStatus.AMBIGUOUS

    # Disabling positive sample leaves no usable positive reference -> INVALID_REFERENCE
    pos_ref.enabled = False
    res2 = rec.recognize_element(scene, profile, "forge.auto_button")
    assert res2.status == RecognitionStatus.INVALID_REFERENCE
