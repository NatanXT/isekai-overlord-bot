"""Unit tests for calibration profile ZIP export/import and concurrency safety."""

from __future__ import annotations

import json
import queue
import zipfile
from pathlib import Path

import numpy as np
import pytest

from isekai_bot.core.config import StorageSettings
from isekai_bot.core.exceptions import StorageError, StoragePathUnsafeError
from isekai_bot.core.paths import ensure_directories, resolve_app_paths
from isekai_bot.ui.controllers.calibration_controller import CalibrationController
from isekai_bot.vision.calibration.calibration_service import CalibrationService
from isekai_bot.vision.capture_storage import CaptureStorageManager


def test_profile_export_and_import_roundtrip_and_collision(tmp_path: Path) -> None:
    paths = resolve_app_paths(bootstrap_dir=tmp_path / "boot", data_root=tmp_path / "data")
    ensure_directories(paths)
    svc = CalibrationService(paths)

    img = np.zeros((100, 100, 3), dtype=np.uint8)
    prof = svc.create_profile("ExportTest", client_width=100, client_height=100)
    svc.create_template_from_roi(prof, "forge.auto_button", img, 5, 5, 20, 20)

    zip_out = tmp_path / "exported_profile.zip"
    svc.export_profile_package(prof.profile_id, zip_out)
    assert zip_out.exists()

    # Importing when profile_id already exists creates a new profile without overwriting
    imported = svc.import_profile_package(zip_out, import_as_new_on_collision=True)
    assert imported.profile_id != prof.profile_id
    assert "(Importado)" in imported.name
    assert len(svc.templates_repo.list_templates(profile_id=imported.profile_id)) == 1


def test_import_rejects_path_traversal_and_hash_mismatch(tmp_path: Path) -> None:
    paths = resolve_app_paths(bootstrap_dir=tmp_path / "boot", data_root=tmp_path / "data")
    ensure_directories(paths)
    svc = CalibrationService(paths)

    bad_zip = tmp_path / "evil.zip"
    with zipfile.ZipFile(bad_zip, "w") as zf:
        zf.writestr("../evil.txt", b"bad")

    with pytest.raises(StoragePathUnsafeError):
        svc.import_profile_package(bad_zip)

    # Hash mismatch
    img = np.zeros((80, 80, 3), dtype=np.uint8)
    prof = svc.create_profile("Valid", client_width=80, client_height=80)
    svc.create_template_from_roi(prof, "forge.auto_button", img, 0, 0, 10, 10)
    good_zip = tmp_path / "good.zip"
    svc.export_profile_package(prof.profile_id, good_zip)

    tampered_zip = tmp_path / "tampered.zip"
    with zipfile.ZipFile(good_zip, "r") as zin, zipfile.ZipFile(tampered_zip, "w") as zout:
        for name in zin.namelist():
            data = zin.read(name)
            if name == "profile.json":
                obj = json.loads(data.decode("utf-8"))
                obj["name"] = "Hacked"
                data = json.dumps(obj).encode("utf-8")
            zout.writestr(name, data)

    with pytest.raises(StorageError, match="SHA-256"):
        svc.import_profile_package(tampered_zip)


def test_controller_discards_stale_async_image_load_on_profile_switch(tmp_path: Path) -> None:
    paths = resolve_app_paths(bootstrap_dir=tmp_path / "boot", data_root=tmp_path / "data")
    ensure_directories(paths)
    svc = CalibrationService(paths)
    storage = CaptureStorageManager(paths, StorageSettings(min_free_disk_mb=1))
    ctrl = CalibrationController(svc, storage, queue.Queue())
    try:
        img_path = tmp_path / "ref.png"
        from PIL import Image

        Image.fromarray(np.zeros((40, 40, 3), dtype=np.uint8)).save(img_path)
        ctrl._run_import_image(img_path, gen=999, expected_img_rev=0)  # stale generation != 0
        assert ctrl.active_image_bgr is None
    finally:
        ctrl.shutdown()
