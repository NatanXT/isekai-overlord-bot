"""Regression tests for R0.1.0-Z.6 guided calibration, catalog PT-BR, and profile sync."""

from __future__ import annotations

import queue
import time
from pathlib import Path

import customtkinter as ctk
import cv2
import numpy as np

from isekai_bot.core.config import AppConfig
from isekai_bot.core.paths import ensure_directories, resolve_app_paths
from isekai_bot.ui.components.calibration_panel import CalibrationPanel
from isekai_bot.ui.components.guided_calibration_view import GuidedCalibrationView
from isekai_bot.ui.controllers.calibration_controller import CalibrationController
from isekai_bot.ui.theme.tokens import DARK_TOKENS
from isekai_bot.vision.calibration.calibration_service import CalibrationService
from isekai_bot.vision.calibration.catalog import TERM_LABELS_PT_BR, ElementCatalog
from isekai_bot.vision.calibration.guided_wizard import (
    GUIDED_JOURNEY_STEPS,
    GuidedJourneyManager,
    JourneyStepState,
)
from isekai_bot.vision.calibration.models import SamplePolarity
from isekai_bot.vision.calibration.smart_suggester import SmartCalibrationSuggester
from isekai_bot.vision.capture_storage import CaptureStorageManager


def test_pt_br_catalog_metadata_and_legacy_ids() -> None:
    cat = ElementCatalog()
    auto = cat.get("forge.auto_button")
    assert auto is not None
    assert auto.display_name_pt == "Botão Auto"
    assert auto.prep_instruction_pt
    assert auto.crop_instruction_pt
    assert auto.validation_criteria_pt
    assert TERM_LABELS_PT_BR["POSITIVE"] == "Referência positiva"
    assert TERM_LABELS_PT_BR["NEGATIVE"] == "Referência negativa"


def test_guided_journey_persistence_skip_and_feature_readiness(tmp_path: Path) -> None:
    paths = resolve_app_paths(tmp_path / "data")
    ensure_directories(paths)
    svc = CalibrationService(paths)
    prof = svc.create_profile("Perfil Teste", client_width=1280, client_height=720)
    progress_file = paths.metadata_dir / "guided_progress.json"

    mgr = GuidedJourneyManager(
        progress_file=progress_file,
        catalog=svc.catalog,
        templates_dir=paths.calibration_templates_dir,
    )
    mgr.set_last_step_index(prof.profile_id, 3)
    mgr.mark_skipped(prof.profile_id, GUIDED_JOURNEY_STEPS[7].step_id, True)

    # Reload from disk to simulate restart
    mgr2 = GuidedJourneyManager(
        progress_file=progress_file,
        catalog=svc.catalog,
        templates_dir=paths.calibration_templates_dir,
    )
    assert mgr2.get_last_step_index(prof.profile_id) == 3
    assert mgr2.get_step_state(prof, GUIDED_JOURNEY_STEPS[7]) == JourneyStepState.SKIPPED
    # Skipping never marks as saved
    readiness = mgr2.assess_profile_readiness(prof)
    assert readiness.observe_equipment is False
    assert readiness.open_auto is False


def test_save_multiple_samples_preserves_selected_element_without_reset_to_auto(
    tmp_path: Path,
    ctk_root: ctk.CTk,
) -> None:
    paths = resolve_app_paths(tmp_path / "data")
    ensure_directories(paths)
    svc = CalibrationService(paths)
    prof = svc.create_profile("Principal", client_width=800, client_height=600)
    ui_q: queue.Queue = queue.Queue()
    ctrl = CalibrationController(
        service=svc,
        storage_manager=CaptureStorageManager(paths, AppConfig().storage),
        ui_queue=ui_q,
    )
    try:
        panel = CalibrationPanel(ctk_root, tokens=DARK_TOKENS, controller=ctrl)
        panel._on_profiles_loaded([prof])
        ctrl.set_active_profile(prof, None)

        img = np.full((300, 400, 3), 50, dtype=np.uint8)
        cv2.rectangle(img, (40, 40), (140, 100), (200, 200, 80), -1)
        ctrl.load_live_capture(img, "cap1")

        # Select forge.auto_dialog (NOT forge.auto_button)
        panel.set_calibration_mode("advanced")
        dialog_lbl = next(
            lbl for lbl, eid in panel._element_map.items() if eid == "forge.auto_dialog"
        )
        panel._element_var.set(dialog_lbl)
        panel._on_element_selected(dialog_lbl)
        assert ctrl.selected_element_id == "forge.auto_dialog"

        # Save 2 consecutive samples for forge.auto_dialog
        ctrl.set_current_roi((40, 40, 100, 60))
        ctrl.save_new_reference_async("amostra 1", SamplePolarity.POSITIVE)
        deadline = time.monotonic() + 2.0
        while (
            len(
                [
                    r
                    for r in (
                        ctrl.active_profile.references.values() if ctrl.active_profile else ()
                    )
                    if r.element_id == "forge.auto_dialog"
                ]
            )
            < 1
            and time.monotonic() < deadline
        ):
            while not ui_q.empty():
                ui_q.get_nowait()()
            time.sleep(0.02)
        while not ui_q.empty():
            ui_q.get_nowait()()
        assert ctrl.selected_element_id == "forge.auto_dialog"
        assert panel._element_map.get(panel._element_var.get()) == "forge.auto_dialog"

        ctrl.set_current_roi((45, 45, 90, 50))
        ctrl.save_new_reference_async("amostra 2", SamplePolarity.POSITIVE)
        deadline = time.monotonic() + 2.0
        while (
            len(
                [
                    r
                    for r in (
                        ctrl.active_profile.references.values() if ctrl.active_profile else ()
                    )
                    if r.element_id == "forge.auto_dialog"
                ]
            )
            < 2
            and time.monotonic() < deadline
        ):
            while not ui_q.empty():
                ui_q.get_nowait()()
            time.sleep(0.02)
        while not ui_q.empty():
            ui_q.get_nowait()()
        assert ctrl.selected_element_id == "forge.auto_dialog"
        assert panel._element_map.get(panel._element_var.get()) == "forge.auto_dialog"
        assert ctrl.active_profile is not None
        refs = [
            r
            for r in ctrl.active_profile.references.values()
            if r.element_id == "forge.auto_dialog"
        ]
        assert len(refs) == 2
    finally:
        ctrl.shutdown()


def test_guided_view_save_stay_save_advance_and_reject_black_capture(
    tmp_path: Path,
    ctk_root: ctk.CTk,
) -> None:
    paths = resolve_app_paths(tmp_path / "data")
    ensure_directories(paths)
    svc = CalibrationService(paths)
    prof = svc.create_profile("Guiado", client_width=800, client_height=600)
    ui_q: queue.Queue = queue.Queue()
    ctrl = CalibrationController(
        service=svc,
        storage_manager=CaptureStorageManager(paths, AppConfig().storage),
        ui_queue=ui_q,
    )
    ctrl.set_active_profile(prof, None)

    capture_state = {"black": True}

    def _cap():
        if capture_state["black"]:
            return (np.zeros((200, 300, 3), dtype=np.uint8), "Tela preta", "MSS")
        scene = np.full((300, 400, 3), 40, dtype=np.uint8)
        cv2.rectangle(scene, (220, 180), (340, 240), (70, 190, 70), -1)
        return (scene, "OK", "PrintWindow")

    try:
        mgr = GuidedJourneyManager(
            progress_file=paths.metadata_dir / "guided_progress.json",
            catalog=svc.catalog,
            templates_dir=paths.calibration_templates_dir,
        )
        view = GuidedCalibrationView(
            ctk_root,
            tokens=DARK_TOKENS,
            controller=ctrl,
            journey_manager=mgr,
            get_connected_window=lambda: object(),  # type: ignore[return-value, arg-type]
            capture_live_with_reason=_cap,
        )
        view.sync_profiles([prof], prof)

        # Black capture must be rejected
        view._on_capture_now()
        assert ctrl.active_image_bgr is None

        # Valid capture accepted
        capture_state["black"] = False
        view._on_capture_now()
        assert ctrl.active_image_bgr is not None

        # Save without advance stays on step 1
        ctrl.set_current_roi((220, 180, 120, 60))
        view._save_current(advance=False)
        deadline = time.monotonic() + 2.0
        while view._saving_in_flight and time.monotonic() < deadline:
            while not ui_q.empty():
                ui_q.get_nowait()()
            time.sleep(0.02)
        assert view.current_step.index == 1

        # Save and advance moves to step 2 only after confirmed persistence
        view._save_current(advance=True)
        deadline = time.monotonic() + 2.0
        while view._saving_in_flight and time.monotonic() < deadline:
            while not ui_q.empty():
                ui_q.get_nowait()()
            time.sleep(0.02)
        assert view.current_step.index == 2, view._validation_label.cget("text")
    finally:
        ctrl.shutdown()


def test_smart_suggester_contextual_indicator_up_and_no_auto_save() -> None:
    scene = np.full((300, 400, 3), 30, dtype=np.uint8)
    # Green arrow region inside indicator box
    cv2.rectangle(scene, (250, 90), (274, 114), (40, 220, 40), -1)
    # Distractor green box far away
    cv2.rectangle(scene, (20, 240), (60, 280), (40, 220, 40), -1)

    suggester = SmartCalibrationSuggester()
    sugs = suggester.suggest_for_step(
        scene,
        "equipment.indicator_up",
        anchor_boxes={"equipment.comparison_indicator_region": (240, 80, 50, 50)},
    )
    assert len(sugs) == 1
    assert sugs[0].element_id == "equipment.indicator_up"
    assert 240 <= sugs[0].x <= 290
    assert "heurística" in sugs[0].notes_pt.lower()
