"""Regression tests for R0.1.0-B.1 pan, numeric editing, preview lifecycle, 4-phase import, and profile CRUD."""

from __future__ import annotations

import json
import queue
import types
import zipfile
from datetime import datetime
from pathlib import Path

import customtkinter as ctk
import numpy as np
import pytest
from PIL import Image

from isekai_bot.core.config import StorageSettings
from isekai_bot.core.exceptions import StorageError
from isekai_bot.core.paths import ensure_directories, resolve_app_paths
from isekai_bot.platform.windows.window_manager import WindowManager
from isekai_bot.platform.windows.window_models import (
    WindowGeometry,
    WindowIdentity,
    WindowInfo,
    WindowState,
)
from isekai_bot.safety.execution_guard import ExecutionGuard
from isekai_bot.ui.components.calibration_panel import CalibrationPanel
from isekai_bot.ui.controllers.calibration_controller import CalibrationController
from isekai_bot.ui.theme.tokens import DARK_TOKENS
from isekai_bot.vision.calibration.calibration_service import CalibrationService
from isekai_bot.vision.calibration.models import SamplePolarity
from isekai_bot.vision.capture_storage import CaptureStorageManager
from isekai_bot.vision.screen_capture import ScreenCaptureService


def _quadrant_bgr(w: int = 160, h: int = 120) -> np.ndarray:
    """Synthetic BGR image with 4 distinct solid color quadrants."""
    img = np.zeros((h, w, 3), dtype=np.uint8)
    img[: h // 2, : w // 2] = [255, 0, 0]  # Top-left: Blue
    img[: h // 2, w // 2 :] = [0, 255, 0]  # Top-right: Green
    img[h // 2 :, : w // 2] = [0, 0, 255]  # Bottom-left: Red
    img[h // 2 :, w // 2 :] = [0, 255, 255]  # Bottom-right: Yellow
    return img


def test_pixel_exact_correspondence_across_roi_preview_and_saved_png(tmp_path: Path) -> None:
    paths = resolve_app_paths(bootstrap_dir=tmp_path / "boot", data_root=tmp_path / "data")
    ensure_directories(paths)
    svc = CalibrationService(paths)
    storage = CaptureStorageManager(paths, StorageSettings(min_free_disk_mb=1))
    ctrl = CalibrationController(svc, storage, queue.Queue())
    try:
        img = _quadrant_bgr(160, 120)
        prof = svc.create_profile("Quadrant", client_width=160, client_height=120)
        ctrl.set_active_profile(prof, None)
        ctrl.load_live_capture(img, "Quadrant")

        # Select inside Green quadrant (top-right: x=90, y=10, w=30, h=20)
        ok, _ = ctrl.set_current_roi((90, 10, 30, 20))
        assert ok is True
        preview = ctrl.get_preview_crop_bgr()
        assert preview is not None and preview.shape == (20, 30, 3)
        assert tuple(preview[0, 0]) == (0, 255, 0)

        _, saved_tpl = svc.create_template_from_roi(
            prof, "forge.auto_button", img, 90, 10, 30, 20, polarity=SamplePolarity.POSITIVE
        )
        tpl_path = svc.templates_repo.resolve_template_path(saved_tpl)
        with Image.open(tpl_path) as saved_img:
            assert saved_img.size == (30, 20)
            assert saved_img.getpixel((0, 0)) == (0, 255, 0)  # RGB Green

        # Move ROI to Red quadrant (bottom-left: x=10, y=70, w=25, h=15)
        ok2, _ = ctrl.set_current_roi((10, 70, 25, 15))
        assert ok2 is True
        preview2 = ctrl.get_preview_crop_bgr()
        assert preview2 is not None and tuple(preview2[0, 0]) == (0, 0, 255)
    finally:
        ctrl.shutdown()


def test_profile_rename_archive_restore_and_delete(tmp_path: Path) -> None:
    paths = resolve_app_paths(bootstrap_dir=tmp_path / "boot", data_root=tmp_path / "data")
    ensure_directories(paths)
    svc = CalibrationService(paths)
    storage = CaptureStorageManager(paths, StorageSettings(min_free_disk_mb=1))
    ctrl = CalibrationController(svc, storage, queue.Queue())
    try:
        prof = svc.create_profile("Orig", client_width=100, client_height=100)
        svc.create_template_from_roi(
            prof, "forge.auto_button", _quadrant_bgr(100, 100), 0, 0, 10, 10
        )
        ctrl.set_active_profile(prof, None)

        renamed = ctrl.rename_active_profile("Renomeado", None)
        assert renamed is not None and renamed.name == "Renomeado"

        ctrl.set_active_profile_archived(True, None)
        assert svc.profiles_repo.list_profiles(include_archived=False) == []
        assert len(svc.profiles_repo.list_profiles(include_archived=True)) == 1

        ctrl.set_active_profile(svc.profiles_repo.load(prof.profile_id), None)
        ctrl.set_active_profile_archived(False, None)
        assert len(svc.profiles_repo.list_profiles(include_archived=False)) == 1

        removed_tpls = ctrl.delete_active_profile()
        assert removed_tpls == 1
        assert svc.profiles_repo.list_profiles(include_archived=True) == []
    finally:
        ctrl.shutdown()


def test_4_phase_import_rejects_undeclared_windows_collision_and_corrupt_template(
    tmp_path: Path,
) -> None:
    paths = resolve_app_paths(bootstrap_dir=tmp_path / "boot", data_root=tmp_path / "data")
    ensure_directories(paths)
    svc = CalibrationService(paths)
    prof = svc.create_profile("Base", client_width=80, client_height=80)
    svc.create_template_from_roi(prof, "forge.auto_button", _quadrant_bgr(80, 80), 0, 0, 10, 10)
    good_zip = tmp_path / "good.zip"
    svc.export_profile_package(prof.profile_id, good_zip)

    # 1. Undeclared file inside ZIP
    undeclared_zip = tmp_path / "undeclared.zip"
    with zipfile.ZipFile(good_zip, "r") as zin, zipfile.ZipFile(undeclared_zip, "w") as zout:
        for name in zin.namelist():
            zout.writestr(name, zin.read(name))
        zout.writestr("extra_sneaky.txt", b"surprise")
    with pytest.raises(StorageError, match="não declarados"):
        svc.import_profile_package(undeclared_zip)

    # 2. Windows case-insensitive collision
    case_zip = tmp_path / "case.zip"
    with zipfile.ZipFile(case_zip, "w") as zf:
        zf.writestr("Profile.json", b"{}")
        zf.writestr("profile.json", b"{}")
    with pytest.raises(StorageError, match="colisão"):
        svc.import_profile_package(case_zip)

    # 3. Corrupted template PNG (valid SHA-256 in manifest, invalid PNG bytes) -> no partial profile!
    corrupt_zip = tmp_path / "corrupt_tpl.zip"
    with zipfile.ZipFile(good_zip, "r") as zin, zipfile.ZipFile(corrupt_zip, "w") as zout:
        manifest = json.loads(zin.read("MANIFEST.json").decode("utf-8"))
        for name in zin.namelist():
            if name == "MANIFEST.json":
                continue
            data = zin.read(name)
            if name.startswith("templates/") and name.endswith(".png"):
                data = b"not-a-valid-png"
                import hashlib

                for entry in manifest["files"]:
                    if entry["path"] == name:
                        entry["sha256"] = hashlib.sha256(data).hexdigest()
            zout.writestr(name, data)
        zout.writestr("MANIFEST.json", json.dumps(manifest).encode("utf-8"))

    before_count = len(svc.profiles_repo.list_profiles(include_archived=True))
    with pytest.raises(StorageError, match="corrompido"):
        svc.import_profile_package(corrupt_zip)
    assert len(svc.profiles_repo.list_profiles(include_archived=True)) == before_count


def test_direct_capture_into_calibration_and_stale_discard(tmp_path: Path) -> None:
    paths = resolve_app_paths(bootstrap_dir=tmp_path / "boot", data_root=tmp_path / "data")
    ensure_directories(paths)
    svc = CalibrationService(paths)
    storage = CaptureStorageManager(paths, StorageSettings(min_free_disk_mb=1))
    ctrl = CalibrationController(svc, storage, queue.Queue())

    win = WindowInfo(
        identity=WindowIdentity(
            10, 20, "IsekaiWaifuOverlord.exe", "IsekaiWaifuOverlord", session_id="s1"
        ),
        title="IsekaiWaifuOverlord",
        geometry=WindowGeometry(0, 0, 80, 60, 0, 0, 80, 60),
        state=WindowState(True, False, True),
        monitor=None,
        updated_at=datetime.now(),
    )

    class FakeBackend:
        def enumerate_windows(self):
            return [win]

        def inspect_hwnd(self, _hwnd: int):
            return win

        def get_virtual_screen_bounds(self):
            return (0, 0, 1920, 1080)

    class FakeMss:
        def grab_bgra(self, _region: dict[str, int]) -> np.ndarray:
            arr = np.zeros((60, 80, 4), dtype=np.uint8)
            arr[:, :] = [255, 0, 0, 255]
            return arr

    try:
        wm = WindowManager(backend=FakeBackend(), own_pid=999)
        cap_svc = ScreenCaptureService(backend=FakeMss())
        ctrl._run_capture_from_game(
            wm, win.identity, cap_svc, ExecutionGuard(), gen=0, sess_id="s1", _op_token="t1"
        )
        assert ctrl.active_image_bgr is not None
        assert ctrl.active_image_bgr.shape == (60, 80, 3)

        # Stale generation must be discarded
        ctrl._run_capture_from_game(
            wm, win.identity, cap_svc, ExecutionGuard(), gen=999, sess_id="s1", _op_token="t2"
        )
        assert ctrl.image_revision == 1
    finally:
        ctrl.shutdown()


@pytest.mark.gui
def test_gui_canvas_pan_numeric_edit_and_multi_image_preview(
    tmp_path: Path, ctk_root: ctk.CTk
) -> None:
    """Exercise real Tk/CTk canvas pan, numeric ROI editing, and 3 consecutive image swaps."""
    paths = resolve_app_paths(bootstrap_dir=tmp_path / "boot", data_root=tmp_path / "data")
    ensure_directories(paths)
    svc = CalibrationService(paths)
    storage = CaptureStorageManager(paths, StorageSettings(min_free_disk_mb=1))
    uq: queue.Queue = queue.Queue()
    ctrl = CalibrationController(svc, storage, uq)

    win = ctk.CTkToplevel(ctk_root)
    win.geometry("900x600")
    try:
        panel = CalibrationPanel(win, DARK_TOKENS, ctrl)
        panel.pack(fill="both", expand=True)
        win.update()

        # 1. Pan mode preserves ROI
        panel._canvas.set_image_bgr(_quadrant_bgr(200, 150))
        ctrl.load_live_capture(_quadrant_bgr(200, 150), "Img1")
        panel._on_image_loaded(ctrl.active_image_bgr, "Img1", False)
        panel._canvas.set_roi((10, 10, 40, 30), notify=True)
        assert ctrl.current_roi == (10, 10, 40, 30)
        assert panel._crop_photo is not None

        panel._canvas.set_tool_mode("pan")
        panel._canvas._on_left_press(types.SimpleNamespace(x=100, y=100))
        panel._canvas._on_left_drag(types.SimpleNamespace(x=140, y=120))
        panel._canvas._on_left_release(types.SimpleNamespace(x=140, y=120))
        assert panel._canvas.pan_offset != (0.0, 0.0)
        assert ctrl.current_roi == (10, 10, 40, 30)

        panel._canvas.reset_view()
        assert panel._canvas.pan_offset == (0.0, 0.0)

        # 2. Numeric editing updates ROI and preview
        panel._roi_x_var.set("25")
        panel._roi_y_var.set("35")
        panel._roi_w_var.set("50")
        panel._roi_h_var.set("45")
        panel._apply_numeric_roi_now()
        assert ctrl.current_roi == (25, 35, 50, 45)
        assert panel._crop_photo is not None

        # 3. Second and third image swaps continue updating preview cleanly
        for idx in range(2, 4):
            ctrl.load_live_capture(_quadrant_bgr(200, 150), f"Img{idx}")
            panel._on_image_loaded(ctrl.active_image_bgr, f"Img{idx}", False)
            assert panel._crop_photo is None  # cleared until new ROI selected
            panel._canvas.set_roi((15, 15, 30, 30), notify=True)
            assert panel._crop_photo is not None

        # 4. Memory stability over 20 consecutive swaps
        for idx in range(20):
            ctrl.load_live_capture(_quadrant_bgr(200, 150), f"Swap{idx}")
            panel._on_image_loaded(ctrl.active_image_bgr, f"Swap{idx}", False)
            panel._canvas.set_roi((5, 5, 20, 20), notify=True)
            assert panel._crop_photo is not None
    finally:
        ctrl.shutdown()
        win.destroy()
