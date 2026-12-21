"""Regression tests for R0.1.0-B.2 independent references, v1->v2 migration, and responsive UI."""

from __future__ import annotations

import json
import queue
from pathlib import Path

import customtkinter as ctk
import numpy as np
import pytest
from PIL import Image

from isekai_bot.core.config import AppConfig, ConfigManager, StorageSettings
from isekai_bot.core.paths import ensure_directories, resolve_app_paths
from isekai_bot.core.state import StateManager
from isekai_bot.platform.windows.window_manager import WindowManager
from isekai_bot.safety.execution_guard import ExecutionGuard
from isekai_bot.ui.components.toast_manager import MAX_VISIBLE_TOASTS, ToastManager
from isekai_bot.ui.controllers.calibration_controller import CalibrationController
from isekai_bot.ui.controllers.diagnostics_controller import DiagnosticsController
from isekai_bot.ui.theme.tokens import DARK_TOKENS
from isekai_bot.vision.calibration.calibration_service import (
    CalibrationService,
    compute_image_source_id,
)
from isekai_bot.vision.calibration.models import SamplePolarity, VisualTemplate
from isekai_bot.vision.capture_storage import CaptureStorageManager
from isekai_bot.vision.screen_capture import ScreenCaptureService


class _NoWinBackend:
    def enumerate_windows(self):
        return []

    def inspect_hwnd(self, _hwnd: int):
        raise RuntimeError("none")

    def get_virtual_screen_bounds(self):
        return (0, 0, 1920, 1080)


def _solid_bgr(color: tuple[int, int, int], w: int = 160, h: int = 120) -> np.ndarray:
    img = np.zeros((h, w, 3), dtype=np.uint8)
    img[:, :] = color
    return img


def test_independent_references_never_overwrite_each_other(tmp_path: Path) -> None:
    paths = resolve_app_paths(bootstrap_dir=tmp_path / "boot", data_root=tmp_path / "data")
    ensure_directories(paths)
    svc = CalibrationService(paths)
    storage = CaptureStorageManager(paths, StorageSettings(min_free_disk_mb=1))
    ctrl = CalibrationController(svc, storage, queue.Queue())
    try:
        prof = svc.create_profile("MultiRef", client_width=160, client_height=120)
        ctrl.set_active_profile(prof, None)
        ctrl.select_element("forge.auto_button")

        # Image A: Blue, ROI A=(10, 10, 30, 20)
        img_a = _solid_bgr((255, 0, 0))
        ref_a = svc.save_new_reference(
            prof,
            "forge.auto_button",
            img_a,
            10,
            10,
            30,
            20,
            source_image_id=compute_image_source_id(img_a),
            source_label="Img A",
            polarity=SamplePolarity.POSITIVE,
        )

        # Image B: Green, ROI B=(80, 50, 40, 25)
        img_b = _solid_bgr((0, 255, 0))
        ref_b = svc.save_new_reference(
            prof,
            "forge.auto_button",
            img_b,
            80,
            50,
            40,
            25,
            source_image_id=compute_image_source_id(img_b),
            source_label="Img B",
            polarity=SamplePolarity.NEGATIVE,
        )

        # Reload profile from disk and confirm both references keep their own coordinates & PNGs
        reloaded = svc.load_and_reconcile_profile(prof.profile_id)
        assert len(reloaded.references) == 2
        ra = reloaded.references[ref_a.reference_id]
        rb = reloaded.references[ref_b.reference_id]

        assert (ra.x, ra.y, ra.width, ra.height) == (10, 10, 30, 20)
        assert (rb.x, rb.y, rb.width, rb.height) == (80, 50, 40, 25)
        assert ra.roi_id != rb.roi_id

        with Image.open(svc.templates_repo.templates_dir / ra.template_rel_path) as pa:
            assert pa.size == (30, 20)
            assert pa.getpixel((0, 0)) == (0, 0, 255)  # Blue in RGB
        with Image.open(svc.templates_repo.templates_dir / rb.template_rel_path) as pb:
            assert pb.size == (40, 25)
            assert pb.getpixel((0, 0)) == (0, 255, 0)  # Green in RGB

        # Reopening Image A restores ROI A automatically
        ctrl.set_active_profile(reloaded, None)
        ctrl.load_live_capture(img_a, "Img A")
        assert ctrl.current_roi == (10, 10, 30, 20)
    finally:
        ctrl.shutdown()


def test_v1_to_v2_migration_recovers_exact_and_marks_ambiguous_for_review(tmp_path: Path) -> None:
    paths = resolve_app_paths(bootstrap_dir=tmp_path / "boot", data_root=tmp_path / "data")
    ensure_directories(paths)
    svc = CalibrationService(paths)

    # Save two legacy templates for forge.auto_button (simulating v1 overwrite ambiguity)
    t1 = svc.templates_repo.save_crop_png(
        _solid_bgr((10, 20, 30), 20, 20),
        VisualTemplate(
            "tpl_1",
            "forge.auto_button",
            "prof_v1",
            "roi_shared",
            "t1.png",
            "prof_v1/forge.auto_button/t1.png",
            20,
            20,
            "",
            "2026-12-18T20:00:00",
            None,
        ),
    )
    t2 = svc.templates_repo.save_crop_png(
        _solid_bgr((40, 50, 60), 30, 30),
        VisualTemplate(
            "tpl_2",
            "forge.auto_button",
            "prof_v1",
            "roi_shared",
            "t2.png",
            "prof_v1/forge.auto_button/t2.png",
            30,
            30,
            "",
            "2026-12-18T20:01:00",
            None,
        ),
    )

    v1_json = {
        "profile_id": "prof_v1",
        "name": "Legacy V1",
        "description": "",
        "schema_version": 1,
        "client_width": 1280,
        "client_height": 720,
        "elements": {
            "forge.auto_button": {
                "roi_id": "roi_shared",
                "element_id": "forge.auto_button",
                "profile_id": "prof_v1",
                "x": 100,
                "y": 100,
                "width": 30,
                "height": 30,
                "normalized_x": 0.078,
                "normalized_y": 0.138,
                "normalized_width": 0.023,
                "normalized_height": 0.041,
                "reference_width": 1280,
                "reference_height": 720,
                "source_capture_id": None,
                "created_at": "",
                "updated_at": "",
            }
        },
    }
    (paths.calibration_profiles_dir / "prof_v1.json").write_text(
        json.dumps(v1_json), encoding="utf-8"
    )

    migrated = svc.load_and_reconcile_profile("prof_v1")
    assert migrated.schema_version == 2
    assert len(migrated.references) == 2
    assert all(r.needs_review is True for r in migrated.references.values())
    assert all(r.x == 0 and r.y == 0 for r in migrated.references.values())
    assert any((paths.calibration_profiles_dir / "backups").glob("prof_v1.v1.*.bak.json"))
    assert svc.templates_repo.resolve_template_path(t1).exists()
    assert svc.templates_repo.resolve_template_path(t2).exists()

    # Idempotent reload
    migrated_again = svc.load_and_reconcile_profile("prof_v1")
    assert len(migrated_again.references) == 2


def test_controller_blocks_save_on_invalid_roi_and_pending_numeric_edit(tmp_path: Path) -> None:
    paths = resolve_app_paths(bootstrap_dir=tmp_path / "boot", data_root=tmp_path / "data")
    ensure_directories(paths)
    svc = CalibrationService(paths)
    storage = CaptureStorageManager(paths, StorageSettings(min_free_disk_mb=1))
    ctrl = CalibrationController(svc, storage, queue.Queue())
    try:
        prof = svc.create_profile("Guard", client_width=100, client_height=100)
        ctrl.set_active_profile(prof, None)
        ctrl.select_element("forge.auto_button")
        ctrl.load_live_capture(_solid_bgr((1, 2, 3), 100, 100), "Img")

        ok, _ = ctrl.set_current_roi((10, 10, 20, 20))
        assert ok is True

        # Out-of-bounds ROI clears current_roi and blocks save
        ok_bad, _ = ctrl.set_current_roi((90, 90, 30, 30))
        assert ok_bad is False
        assert ctrl.current_roi is None
        assert ctrl.save_current_roi() is False

        # Valid ROI + pending numeric edit blocks save
        ctrl.set_current_roi((10, 10, 20, 20))
        ctrl.set_pending_numeric_edit(True)
        assert ctrl.save_current_roi() is False
    finally:
        ctrl.shutdown()


@pytest.mark.gui
def test_gui_responsiveness_collapsible_logs_and_toasts(tmp_path: Path, ctk_root: ctk.CTk) -> None:
    paths = resolve_app_paths(bootstrap_dir=tmp_path / "boot", data_root=tmp_path / "data")
    ensure_directories(paths)
    cfg = AppConfig.default()
    cm = ConfigManager(paths.config_file)
    uq: queue.Queue = queue.Queue()
    sm = CaptureStorageManager(paths, cfg.storage)

    diag_ctrl = DiagnosticsController(
        paths,
        cfg,
        cm,
        StateManager(),
        WindowManager(backend=_NoWinBackend(), own_pid=999),
        ScreenCaptureService(),
        sm,
        ExecutionGuard(),
        uq,
    )
    cal_ctrl = CalibrationController(CalibrationService(paths), sm, uq)

    # Test LogPanel collapse/expand, ToastManager, and CalibrationPanel responsiveness inside ctk_root
    from isekai_bot.ui.components.calibration_panel import CalibrationPanel
    from isekai_bot.ui.components.log_panel import LogPanel

    container = ctk_root
    win_frame = container
    import customtkinter as ctk_local

    top = ctk_local.CTkToplevel(win_frame)
    try:
        top.grid_columnconfigure(0, weight=1)
        top.grid_rowconfigure(0, weight=1)
        panel = CalibrationPanel(top, DARK_TOKENS, cal_ctrl)
        panel.grid(row=0, column=0, sticky="nsew")
        logs = LogPanel(top, DARK_TOKENS, on_open_folder=lambda: None)
        logs.grid(row=1, column=0, sticky="ew")

        for w, h in [(1040, 700), (1280, 720)]:
            top.geometry(f"{w}x{h}")
            logs.set_collapsed(True)
            top.update()
            assert logs.is_collapsed is True
            assert panel._btn_save_sample.winfo_height() > 0
            btn_bottom = (
                panel._btn_save_sample.winfo_rooty() + panel._btn_save_sample.winfo_height()
            )
            top_bottom = top.winfo_rooty() + top.winfo_height()
            assert btn_bottom <= top_bottom

        logs.set_collapsed(False)
        top.update()
        assert logs.is_collapsed is False

        tm = ToastManager(top, DARK_TOKENS)
        for i in range(5):
            tm.show(f"Msg {i}", "info")
        assert tm.active_count == MAX_VISIBLE_TOASTS
        tm.clear_all()
        assert tm.active_count == 0
    finally:
        cal_ctrl.shutdown()
        diag_ctrl.shutdown()
        top.destroy()
