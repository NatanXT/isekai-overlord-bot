"""Unit tests for calibration templates, multiple samples, and isolation from FIFO retention."""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pytest

from isekai_bot.core.config import StorageSettings
from isekai_bot.core.exceptions import StorageError
from isekai_bot.core.paths import ensure_directories, resolve_app_paths
from isekai_bot.platform.windows.window_models import WindowGeometry, WindowIdentity
from isekai_bot.vision.calibration.calibration_service import CalibrationService
from isekai_bot.vision.calibration.models import SamplePolarity
from isekai_bot.vision.capture_storage import CaptureStorageManager
from isekai_bot.vision.image_models import CaptureResult, CaptureStatus


def _synthetic_bgr(seed: int = 1) -> np.ndarray:
    rng = np.random.default_rng(seed=seed)
    return rng.integers(0, 255, size=(120, 160, 3), dtype=np.uint8)


def test_multiple_samples_polarity_and_isolation_from_fifo_retention(tmp_path: Path) -> None:
    paths = resolve_app_paths(bootstrap_dir=tmp_path / "boot", data_root=tmp_path / "data")
    ensure_directories(paths)
    storage = CaptureStorageManager(
        paths, StorageSettings(max_saved_captures=1, min_free_disk_mb=1)
    )
    svc = CalibrationService(paths)

    img = _synthetic_bgr(1)
    cap = CaptureResult(
        status=CaptureStatus.SUCCESS,
        timestamp=datetime(2026, 12, 18, 21, 0, 0),
        width=160,
        height=120,
        geometry=WindowGeometry(0, 0, 160, 120, 0, 0, 160, 120),
        window_identity=WindowIdentity(1, 2, "IsekaiWaifuOverlord.exe"),
        duration_ms=1.0,
        image_bgr=img,
    )
    e1, _ = storage.save_capture(cap)

    prof = svc.create_profile("Teste", client_width=160, client_height=120)
    _, t_pos = svc.create_template_from_roi(
        prof,
        "equipment.indicator_up",
        img,
        10,
        10,
        24,
        24,
        source_capture_id=e1.capture_id,
        polarity=SamplePolarity.POSITIVE,
    )
    _, t_neg = svc.create_template_from_roi(
        prof,
        "equipment.indicator_up",
        img,
        40,
        10,
        24,
        24,
        source_capture_id=e1.capture_id,
        polarity=SamplePolarity.NEGATIVE,
    )

    # Trigger FIFO retention removing source temporary capture e1
    cap2 = CaptureResult(
        status=CaptureStatus.SUCCESS,
        timestamp=datetime(2026, 12, 18, 21, 0, 0) + timedelta(seconds=5),
        width=160,
        height=120,
        geometry=WindowGeometry(0, 0, 160, 120, 0, 0, 160, 120),
        window_identity=WindowIdentity(1, 2, "IsekaiWaifuOverlord.exe"),
        duration_ms=1.0,
        image_bgr=_synthetic_bgr(2),
    )
    storage.save_capture(cap2)

    # Templates survive source temporary screenshot eviction
    tpls = svc.templates_repo.list_templates(
        profile_id=prof.profile_id, element_id="equipment.indicator_up"
    )
    assert {t.template_id for t in tpls} == {t_pos.template_id, t_neg.template_id}
    assert svc.templates_repo.resolve_template_path(t_pos).exists()
    assert svc.templates_repo.resolve_template_path(t_neg).exists()


def test_template_delete_checks_sha256_integrity(tmp_path: Path) -> None:
    paths = resolve_app_paths(bootstrap_dir=tmp_path / "boot", data_root=tmp_path / "data")
    ensure_directories(paths)
    svc = CalibrationService(paths)
    prof = svc.create_profile("T", client_width=160, client_height=120)
    _, tpl = svc.create_template_from_roi(
        prof, "forge.start_button", _synthetic_bgr(), 0, 0, 20, 20
    )

    t_path = svc.templates_repo.resolve_template_path(tpl)
    t_path.write_bytes(b"corrupted")
    with pytest.raises(StorageError, match="SHA-256"):
        svc.templates_repo.delete_template(tpl.template_id)
