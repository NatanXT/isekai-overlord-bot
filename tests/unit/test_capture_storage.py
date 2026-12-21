"""Unit tests for CaptureStorageManager, FIFO retention, protection, and safety."""

from __future__ import annotations

import time
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pytest

from isekai_bot.core.config import StorageSettings
from isekai_bot.core.exceptions import StorageCapacityError
from isekai_bot.core.paths import ensure_directories, resolve_app_paths
from isekai_bot.platform.windows.window_models import WindowGeometry, WindowIdentity
from isekai_bot.vision.capture_storage import CaptureStorageManager
from isekai_bot.vision.image_models import CaptureResult, CaptureStatus


def _make_capture(ts_offset_sec: int = 0, width: int = 64, height: int = 48) -> CaptureResult:
    rng = np.random.default_rng(seed=ts_offset_sec + 1)
    img = rng.integers(0, 255, size=(height, width, 3), dtype=np.uint8)
    return CaptureResult(
        status=CaptureStatus.SUCCESS,
        timestamp=datetime(2026, 12, 18, 20, 0, 0) + timedelta(seconds=ts_offset_sec),
        width=width,
        height=height,
        geometry=WindowGeometry(0, 0, width, height, 0, 0, width, height),
        window_identity=WindowIdentity(
            hwnd=100,
            pid=200,
            process_name="IsekaiWaifuOverlord.exe",
            title="IsekaiWaifuOverlord",
            session_id="sess-1",
        ),
        duration_ms=5.0,
        image_bgr=img,
    )


def test_fifo_retention_enforces_max_count_and_preserves_protected_and_external(
    tmp_path: Path,
) -> None:
    paths = resolve_app_paths(bootstrap_dir=tmp_path / "boot", data_root=tmp_path / "data")
    ensure_directories(paths)
    settings = StorageSettings(
        max_saved_captures=2,
        max_storage_mb=50,
        min_free_disk_mb=1,
        cleanup_after_save=True,
    )
    mgr = CaptureStorageManager(paths, settings)

    # External unregistered file must never be touched
    external_file = paths.captures_dir / "external_manual_file.png"
    external_file.write_bytes(b"external")

    e1, _ = mgr.save_capture(_make_capture(1))
    e2, _ = mgr.save_capture(_make_capture(2))
    mgr.protect_capture(e1.capture_id)
    e3, _ = mgr.save_capture(_make_capture(3))
    e4, cleanup = mgr.save_capture(_make_capture(4))

    assert cleanup is not None and cleanup.removed_count == 1
    remaining = mgr.list_captures()
    remaining_ids = {e.capture_id for e in remaining}

    assert e1.capture_id in remaining_ids  # Protected preserved
    assert e2.capture_id not in remaining_ids  # Oldest temporary removed
    assert e3.capture_id in remaining_ids
    assert e4.capture_id in remaining_ids
    assert external_file.exists()


def test_manual_cleanup_preserves_protected_and_external(tmp_path: Path) -> None:
    paths = resolve_app_paths(bootstrap_dir=tmp_path / "boot", data_root=tmp_path / "data")
    ensure_directories(paths)
    mgr = CaptureStorageManager(paths, StorageSettings(min_free_disk_mb=1))

    external = paths.captures_dir / "keep_external.png"
    external.write_bytes(b"123")

    e1, _ = mgr.save_capture(_make_capture(1))
    e2, _ = mgr.save_capture(_make_capture(2))
    mgr.protect_capture(e1.capture_id)

    plan = mgr.plan_clear_temporary()
    assert plan.file_count == 1
    assert plan.eligible_ids == (e2.capture_id,)

    res = mgr.clear_temporary_captures(plan)
    assert res.removed_count == 1
    assert (paths.protected_dir / e1.filename).exists()
    assert external.exists()


def test_insufficient_free_disk_blocks_save(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = resolve_app_paths(bootstrap_dir=tmp_path / "boot", data_root=tmp_path / "data")
    ensure_directories(paths)
    mgr = CaptureStorageManager(paths, StorageSettings(min_free_disk_mb=1024))
    monkeypatch.setattr(mgr, "_get_free_disk_bytes", lambda: 100 * 1024 * 1024)

    with pytest.raises(StorageCapacityError):
        mgr.save_capture(_make_capture(1))


def test_corrupted_manifest_and_stale_temp_recovery(tmp_path: Path) -> None:
    paths = resolve_app_paths(bootstrap_dir=tmp_path / "boot", data_root=tmp_path / "data")
    ensure_directories(paths)
    mgr = CaptureStorageManager(paths, StorageSettings(min_free_disk_mb=1))

    mgr.manifest_path.write_text("{corrupted!", encoding="utf-8")
    stale_tmp = paths.temp_dir / ".isekai_cap_abandoned.tmp"
    stale_tmp.write_bytes(b"")
    mgr._save_owned_temps_unlocked({stale_tmp.name})
    unknown_tmp = paths.temp_dir / "user_file.txt"
    unknown_tmp.write_text("keep", encoding="utf-8")

    assert mgr.clean_stale_temp_files(min_age_sec=0.0) == 1
    assert not stale_tmp.exists()
    assert unknown_tmp.exists()
    assert mgr.list_captures() == []
    assert mgr.manifest_path.with_suffix(".corrupt.json").exists()


def test_unprotect_makes_capture_eligible_again(tmp_path: Path) -> None:
    paths = resolve_app_paths(bootstrap_dir=tmp_path / "boot", data_root=tmp_path / "data")
    ensure_directories(paths)
    mgr = CaptureStorageManager(paths, StorageSettings(max_saved_captures=1, min_free_disk_mb=1))

    e1, _ = mgr.save_capture(_make_capture(1))
    mgr.protect_capture(e1.capture_id)
    assert (paths.protected_dir / e1.filename).exists()

    mgr.unprotect_capture(e1.capture_id)
    assert (paths.captures_dir / e1.filename).exists()

    time.sleep(0.01)
    mgr.save_capture(_make_capture(2))
    assert [e.filename for e in mgr.list_captures()] != [e1.filename]
