"""Regression tests for R0.1.0-A.2 storage lock, identity, collisions, and retention safety."""

from __future__ import annotations

import json
import os
import time
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pytest

from isekai_bot.core.config import StorageSettings
from isekai_bot.core.exceptions import StorageError
from isekai_bot.core.paths import ensure_directories, resolve_app_paths
from isekai_bot.platform.windows.window_models import WindowGeometry, WindowIdentity
from isekai_bot.vision.capture_storage import (
    MANIFEST_SCHEMA_VERSION,
    PNG_MAGIC,
    STORAGE_LOCK_FILENAME,
    CaptureStorageManager,
    _release_os_lock,
    _try_acquire_os_lock,
)
from isekai_bot.vision.image_models import CaptureResult, CaptureStatus


def _make_capture(ts_offset_sec: int = 0) -> CaptureResult:
    rng = np.random.default_rng(seed=ts_offset_sec + 10)
    img = rng.integers(0, 255, size=(48, 64, 3), dtype=np.uint8)
    return CaptureResult(
        status=CaptureStatus.SUCCESS,
        timestamp=datetime(2026, 12, 18, 20, 30, 0) + timedelta(seconds=ts_offset_sec),
        width=64,
        height=48,
        geometry=WindowGeometry(0, 0, 64, 48, 0, 0, 64, 48),
        window_identity=WindowIdentity(
            hwnd=100,
            pid=200,
            process_name="IsekaiWaifuOverlord.exe",
            title="IsekaiWaifuOverlord",
            session_id="sess-a2",
        ),
        duration_ms=4.0,
        image_bgr=img,
    )


def _setup_mgr(tmp_path: Path, max_captures: int = 10) -> tuple[CaptureStorageManager, object]:
    paths = resolve_app_paths(bootstrap_dir=tmp_path / "boot", data_root=tmp_path / "data")
    ensure_directories(paths)
    mgr = CaptureStorageManager(
        paths,
        StorageSettings(
            max_saved_captures=max_captures,
            max_storage_mb=50,
            min_free_disk_mb=1,
            cleanup_after_save=True,
        ),
    )
    return (mgr, paths)


def test_abandoned_lock_file_is_recovered_automatically(tmp_path: Path) -> None:
    mgr, paths = _setup_mgr(tmp_path)
    lock_file = paths.metadata_dir / STORAGE_LOCK_FILENAME
    lock_file.write_text("999999\n", encoding="ascii")

    entry, _ = mgr.save_capture(_make_capture(1))
    assert (paths.captures_dir / entry.filename).exists()


def test_active_os_lock_blocks_concurrent_acquisition(tmp_path: Path) -> None:
    mgr, paths = _setup_mgr(tmp_path)
    lock_file = paths.metadata_dir / STORAGE_LOCK_FILENAME
    fd = os.open(str(lock_file), os.O_CREAT | os.O_RDWR)
    assert _try_acquire_os_lock(fd) is True
    try:
        with (
            pytest.raises(StorageError, match="Armazenamento ocupado"),
            mgr._storage_lock(timeout_sec=0.15),
        ):
            pass
    finally:
        _release_os_lock(fd)
        os.close(fd)


def test_tampered_file_hash_or_size_is_not_deleted_and_marks_limits_unsatisfied(
    tmp_path: Path,
) -> None:
    mgr, paths = _setup_mgr(tmp_path, max_captures=1)
    e1, _ = mgr.save_capture(_make_capture(1))
    target = paths.captures_dir / e1.filename

    # External replacement with same name (different size and SHA-256)
    target.write_bytes(b"replaced-by-external-tool")

    e2, cleanup = mgr.save_capture(_make_capture(2))
    assert target.exists()
    assert target.read_bytes() == b"replaced-by-external-tool"
    assert (paths.captures_dir / e2.filename).exists()
    assert cleanup is not None
    assert cleanup.failed_count == 1
    assert cleanup.limits_satisfied is False
    assert "ATENÇÃO" in cleanup.summary


def test_protect_capture_rejects_tampered_file(tmp_path: Path) -> None:
    mgr, paths = _setup_mgr(tmp_path)
    e1, _ = mgr.save_capture(_make_capture(1))
    (paths.captures_dir / e1.filename).write_bytes(b"tampered")

    with pytest.raises(StorageError, match="Operação recusada"):
        mgr.protect_capture(e1.capture_id)
    assert (paths.captures_dir / e1.filename).read_bytes() == b"tampered"


def test_invalid_manifest_entries_are_rejected(tmp_path: Path) -> None:
    mgr, paths = _setup_mgr(tmp_path)
    e1, _ = mgr.save_capture(_make_capture(1))

    payload = json.loads(mgr.manifest_path.read_text(encoding="utf-8"))
    payload["captures"].extend(
        [
            {
                "capture_id": "bad-traversal",
                "filename": "../evil.png",
                "rel_path": "captures/../evil.png",
                "created_at": "2026-12-18T20:00:00",
                "size_bytes": 100,
                "sha256": "a" * 64,
                "protected": False,
                "width": 64,
                "height": 48,
            },
            {
                "capture_id": e1.capture_id,  # duplicate ID
                "filename": "dup.png",
                "rel_path": "captures/dup.png",
                "created_at": "2026-12-18T20:00:00",
                "size_bytes": 100,
                "sha256": "b" * 64,
                "protected": False,
                "width": 64,
                "height": 48,
            },
            {
                "capture_id": "bad-hash",
                "filename": "bad.png",
                "rel_path": "captures/bad.png",
                "created_at": "2026-12-18T20:00:00",
                "size_bytes": 100,
                "sha256": "not-a-sha256",
                "protected": False,
                "width": 64,
                "height": 48,
            },
        ]
    )
    payload["schema_version"] = MANIFEST_SCHEMA_VERSION
    mgr.manifest_path.write_text(json.dumps(payload), encoding="utf-8")

    listed = mgr.list_captures()
    assert [e.capture_id for e in listed] == [e1.capture_id]


def test_protect_and_unprotect_handle_destination_collision_safely(tmp_path: Path) -> None:
    mgr, paths = _setup_mgr(tmp_path)
    e1, _ = mgr.save_capture(_make_capture(1))
    original_name = e1.filename

    # Create pre-existing collision in protected/
    collision_prot = paths.protected_dir / original_name
    collision_prot.write_bytes(b"keep-existing-protected")

    protected_entry = mgr.protect_capture(e1.capture_id)
    assert protected_entry.protected is True
    assert protected_entry.filename != original_name
    assert collision_prot.read_bytes() == b"keep-existing-protected"
    assert (paths.protected_dir / protected_entry.filename).exists()

    # Create collision in captures/ for the unprotected target name
    collision_cap = paths.captures_dir / protected_entry.filename
    collision_cap.write_bytes(b"keep-existing-capture")

    unprotected_entry = mgr.unprotect_capture(e1.capture_id)
    assert unprotected_entry.protected is False
    assert unprotected_entry.filename != protected_entry.filename
    assert collision_cap.read_bytes() == b"keep-existing-capture"
    assert (paths.captures_dir / unprotected_entry.filename).exists()


def test_protect_capture_rolls_back_move_when_manifest_save_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    mgr, paths = _setup_mgr(tmp_path)
    e1, _ = mgr.save_capture(_make_capture(1))

    def _fail_save(_entries: object) -> None:
        raise StorageError("Simulated manifest write error")

    monkeypatch.setattr(mgr, "_save_manifest_unlocked", _fail_save)

    with pytest.raises(StorageError, match="operação revertida"):
        mgr.protect_capture(e1.capture_id)

    assert (paths.captures_dir / e1.filename).exists()
    assert not (paths.protected_dir / e1.filename).exists()


def test_clean_stale_temp_files_respects_active_age_and_ownership(tmp_path: Path) -> None:
    mgr, paths = _setup_mgr(tmp_path)

    active_tmp = paths.temp_dir / ".isekai_cap_active.tmp"
    active_tmp.write_bytes(PNG_MAGIC + b"123")
    mgr._active_temp_files.add(active_tmp.resolve())

    recent_tmp = paths.temp_dir / ".isekai_cap_recent.tmp"
    recent_tmp.write_bytes(PNG_MAGIC + b"123")

    external_prefix_tmp = paths.temp_dir / ".isekai_cap_notes.tmp"
    external_prefix_tmp.write_text("user notes, not a PNG", encoding="utf-8")

    abandoned_png_tmp = paths.temp_dir / ".isekai_cap_old.tmp"
    abandoned_png_tmp.write_bytes(PNG_MAGIC + b"old")
    mgr._save_owned_temps_unlocked({abandoned_png_tmp.name})

    # External file with identical bot prefix, .tmp suffix, PNG magic, and old mtime must be preserved
    unregistered_png_tmp = paths.temp_dir / ".isekai_cap_external_like.tmp"
    unregistered_png_tmp.write_bytes(PNG_MAGIC + b"ext")

    old_time = time.time() - 600
    os.utime(abandoned_png_tmp, (old_time, old_time))
    os.utime(external_prefix_tmp, (old_time, old_time))
    os.utime(unregistered_png_tmp, (old_time, old_time))

    removed = mgr.clean_stale_temp_files(min_age_sec=300.0)
    assert removed == 1
    assert not abandoned_png_tmp.exists()
    assert active_tmp.exists()
    assert recent_tmp.exists()
    assert external_prefix_tmp.exists()
    assert unregistered_png_tmp.exists()


def test_same_size_sha256_mismatch_blocks_protect_and_delete(tmp_path: Path) -> None:
    mgr, paths = _setup_mgr(tmp_path, max_captures=1)
    e1, _ = mgr.save_capture(_make_capture(1))
    target = paths.captures_dir / e1.filename
    original_bytes = target.read_bytes()
    # Flip first byte while preserving exact byte length
    tampered = bytes([original_bytes[0] ^ 0xFF]) + original_bytes[1:]
    assert len(tampered) == len(original_bytes)
    target.write_bytes(tampered)

    with pytest.raises(StorageError, match="SHA-256 divergente"):
        mgr.protect_capture(e1.capture_id)
    assert target.read_bytes() == tampered


def test_failed_rollback_reports_real_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    mgr, _ = _setup_mgr(tmp_path)
    e1, _ = mgr.save_capture(_make_capture(1))

    def _fail_save(_entries: object) -> None:
        raise StorageError("Manifest error")

    def _fail_link(*_args: object, **_kwargs: object) -> None:
        raise OSError("Simulated rollback link failure")

    monkeypatch.setattr(mgr, "_save_manifest_unlocked", _fail_save)
    orig_move = CaptureStorageManager._atomic_move_no_overwrite
    call_count = {"n": 0}

    def _move_once(src: Path, dst: Path) -> None:
        call_count["n"] += 1
        if call_count["n"] == 1:
            orig_move(src, dst)
        else:
            _fail_link()

    monkeypatch.setattr(
        CaptureStorageManager, "_atomic_move_no_overwrite", staticmethod(_move_once)
    )

    with pytest.raises(StorageError, match="falha ao reverter movimentação"):
        mgr.protect_capture(e1.capture_id)
