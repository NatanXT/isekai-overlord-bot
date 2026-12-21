"""Regression tests for R0.1.0-Z.1 audit findings (UI wizard, hammers, rarity, cycle, equipment, exporter)."""

from __future__ import annotations

import json
import queue
import zipfile
from datetime import datetime
from pathlib import Path

import customtkinter as ctk
import cv2
import numpy as np

from isekai_bot.automation.action_executor import ActionExecutor
from isekai_bot.automation.click_validation import ClickValidator
from isekai_bot.automation.forge_workflow import ForgeWorkflowEngine, assess_forge_readiness
from isekai_bot.automation.input_adapter import InputAdapter, SimulatedInputBackend
from isekai_bot.automation.models import (
    EquipmentPolicy,
    ExecutionMode,
    WorkflowState,
)
from isekai_bot.automation.session_history import SessionHistoryStore
from isekai_bot.core.config import StorageSettings
from isekai_bot.core.paths import ensure_directories, resolve_app_paths
from isekai_bot.platform.windows.window_models import (
    MonitorInfo,
    WindowGeometry,
    WindowIdentity,
    WindowInfo,
    WindowState,
)
from isekai_bot.review.exporter import ExportReviewOptions, export_review_package
from isekai_bot.safety.automation_guard import AutomationAuthorization, AutomationGuard
from isekai_bot.safety.emergency_stop import EmergencyStopController
from isekai_bot.ui.components.calibration_panel import CalibrationPanel
from isekai_bot.ui.controllers.calibration_controller import CalibrationController
from isekai_bot.ui.theme.tokens import DARK_TOKENS
from isekai_bot.vision.calibration.calibration_service import (
    CalibrationService,
    compute_image_source_id,
)
from isekai_bot.vision.calibration.guided_wizard import GuidedCalibrationWizard
from isekai_bot.vision.calibration.models import CalibrationProfile
from isekai_bot.vision.capture_storage import CaptureStorageManager
from isekai_bot.vision.recognition.game_state_detector import GameStateDetector
from isekai_bot.vision.recognition.hammer_analyzer import HammerDropdownAnalyzer
from isekai_bot.vision.recognition.models import (
    ArrowClassification,
    BoundingBox,
    ElementRecognitionResult,
    GameScreenState,
    GameStateSnapshot,
    HammerOptionCandidate,
    HammerRecognitionResult,
    IndicatorAnalysisResult,
    OptionAvailability,
    RarityRecognitionResult,
    RaritySelectorState,
    RecognitionStatus,
)
from isekai_bot.vision.recognition.recognition_service import RecognitionService


def _win() -> WindowInfo:
    return WindowInfo(
        identity=WindowIdentity(
            hwnd=1001,
            pid=2002,
            process_name="IsekaiWaifuOverlord.exe",
            executable_path=None,
            class_name="Unity",
            process_created_at=111,
            session_id="s1",
        ),
        title="IsekaiWaifuOverlord",
        geometry=WindowGeometry(0, 0, 800, 600, 0, 0, 800, 600),
        state=WindowState(True, False, True, True),
        monitor=MonitorInfo("D1", 0, 0, 1920, 1080, 1920, 1080, True, 96, 100),
        updated_at=datetime.now(),
    )


class _StubWM:
    def __init__(self, win: WindowInfo) -> None:
        self.win = win

    def refresh_window(self, _identity: WindowIdentity) -> WindowInfo:
        return self.win

    def get_virtual_screen_bounds(self) -> tuple[int, int, int, int]:
        return (0, 0, 1920, 1080)

    def is_point_in_target_window(self, _sx: int, _sy: int, _hwnd: int) -> bool:
        return True


def _det(eid: str, box: BoundingBox | None = None) -> ElementRecognitionResult:
    return ElementRecognitionResult(
        element_id=eid,
        friendly_name=eid,
        status=RecognitionStatus.DETECTED,
        detected_box=box or BoundingBox(50, 50, 40, 20),
        score=0.95,
        session_id="s1",
        frame_id="f1",
    )


class _SeqDetector:
    def __init__(self, snaps: list[GameStateSnapshot]) -> None:
        self._snaps = list(snaps)
        self._idx = 0

    def detect_state(self, *_args, **_kwargs) -> GameStateSnapshot:
        snap = self._snaps[min(self._idx, len(self._snaps) - 1)]
        self._idx += 1
        return snap


def test_guided_wizard_ui_callback_and_invalid_reference_detection(
    tmp_path: Path, ctk_root: ctk.CTk
) -> None:
    paths = resolve_app_paths(bootstrap_dir=tmp_path / "b", data_root=tmp_path / "d")
    ensure_directories(paths)
    cal = CalibrationService(paths)
    prof = cal.create_profile("WizardTest", client_width=400, client_height=300)
    img = np.full((300, 400, 3), 30, dtype=np.uint8)
    cv2.rectangle(img, (20, 20), (80, 60), (100, 200, 50), -1)
    src_id = compute_image_source_id(img)
    ref = cal.save_new_reference(prof, "forge.auto_button", img, 20, 20, 60, 40, src_id)
    # Corrupt / remove PNG on disk to ensure wizard detects invalid reference
    (paths.calibration_templates_dir / ref.template_rel_path).unlink()

    wizard = GuidedCalibrationWizard(cal.catalog, templates_dir=paths.calibration_templates_dir)
    step = wizard.next_step(prof, feature_name="Abrir Auto")
    assert step is not None
    assert step.element_id == "forge.auto_button"
    assert "inválida" in step.reason_pt.lower() or "ausente" in step.reason_pt.lower()

    # Check rarity parameterization (mythic instead of hardcoded legendary)
    step_rarity = wizard.next_step(
        prof, feature_name="Configurar raridade", desired_rarity_id="rarity.mythic"
    )
    assert step_rarity is not None
    assert step_rarity.element_id == "forge.rarity_selector"
    missing_mythic = wizard.missing_for_feature(
        prof, "Configurar raridade", desired_rarity_id="rarity.mythic"
    )
    assert "rarity.mythic" in missing_mythic
    assert "rarity.legendary" not in missing_mythic

    # Invoke CalibrationPanel._on_guided_wizard directly via real UI callback
    top = ctk.CTkToplevel(ctk_root)
    toasts: list[tuple[str, str]] = []
    ctrl = CalibrationController(
        cal, CaptureStorageManager(paths, StorageSettings()), ui_queue=queue.Queue()
    )
    panel = CalibrationPanel(
        top,
        tokens=DARK_TOKENS,
        controller=ctrl,
        notify_toast=lambda msg, lvl: toasts.append((msg, lvl)),
    )
    ctrl._active_profile = prof
    panel._on_guided_wizard()
    assert toasts and toasts[-1][1] == "info"
    assert "Botão Auto" in panel._elem_desc_label.cget("text")
    top.destroy()


def test_hammer_digit_ocr_and_unknown_quantity_blocked() -> None:
    analyzer = HammerDropdownAnalyzer()
    crop = np.full((36, 90, 3), 25, dtype=np.uint8)
    cv2.putText(crop, "25", (18, 28), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (240, 240, 240), 2)
    qty, conf = analyzer.extract_quantity(crop)
    assert qty == 25
    assert conf > 0.5

    # ForgeWorkflowEngine must block MAX_AVAILABLE when only unknown-quantity options exist
    win = _win()
    wm = _StubWM(win)
    estop = EmergencyStopController()
    sim = SimulatedInputBackend()
    executor = ActionExecutor(ClickValidator(AutomationGuard(estop)), InputAdapter(sim))
    unknown_opt = HammerOptionCandidate(
        label="Opção desconhecida",
        quantity=None,
        box=BoundingBox(90, 100, 60, 24),
        is_available=True,
        reason="Sem dígito",
        availability=OptionAvailability.AVAILABLE,
        confidence=0.8,
    )
    s_open = GameStateSnapshot(
        state=GameScreenState.AUTO_FORGE_MENU,
        reason="open",
        session_id="s1",
        frame_id="f1",
        frame_width=800,
        frame_height=600,
        element_results={"forge.hammer_options_region": _det("forge.hammer_options_region")},
        rarity_result=RarityRecognitionResult(
            RaritySelectorState.DESIRED_SELECTED, "rarity.legendary", "Lendário"
        ),
        hammer_result=HammerRecognitionResult(
            None,
            False,
            False,
            None,
            "open",
            selector_box=BoundingBox(50, 50, 40, 20),
            options_region_box=BoundingBox(90, 90, 60, 80),
            is_dropdown_open=True,
            options=(unknown_opt,),
        ),
    )
    wf = ForgeWorkflowEngine(
        detector=_SeqDetector([s_open]),  # type: ignore[arg-type]
        executor=executor,
        window_manager=wm,  # type: ignore[arg-type]
        emergency_stop=estop,
        capture_with_reason_fn=lambda: (np.zeros((600, 800, 3), dtype=np.uint8), "f1", ""),
        get_window_fn=lambda: win,
        stabilization_delay_s=0.01,
    )
    prof = CalibrationProfile(
        profile_id="p1", name="P1", description="", client_width=800, client_height=600
    )
    auth = AutomationAuthorization(
        mode=ExecutionMode.SINGLE_FORGE_RUN,
        real_execution_authorized=True,
        terms_confirmed=True,
        hammer_consumption_authorized=True,
        authorized_profile_id="p1",
        authorized_rarity_id="rarity.legendary",
        authorized_session_id="s1",
    )
    prog = wf.run(prof, auth, desired_rarity_id="rarity.legendary")
    assert prog.state == WorkflowState.PAUSED
    assert len(sim.clicks) == 0


def test_rarity_not_selected_without_closed_selector_box() -> None:
    res = GameStateDetector._inspect_rarity_state(
        {
            "rarity.legendary": _det("rarity.legendary", BoundingBox(100, 100, 60, 20)),
        },
        "rarity.legendary",
    )
    assert res.state == RaritySelectorState.INCONCLUSIVE


def test_continuous_cycle_processes_last_equipment_and_deduplicates_observe() -> None:
    win = _win()
    wm = _StubWM(win)
    estop = EmergencyStopController()
    sim = SimulatedInputBackend()
    executor = ActionExecutor(ClickValidator(AutomationGuard(estop)), InputAdapter(sim))

    idle = GameStateSnapshot(
        state=GameScreenState.FORGE_IDLE,
        reason="idle",
        session_id="s1",
        frame_id="f1",
        frame_width=800,
        frame_height=600,
        element_results={"forge.auto_button": _det("forge.auto_button")},
    )
    eq_found = GameStateSnapshot(
        state=GameScreenState.EQUIPMENT_FOUND,
        reason="found",
        session_id="s1",
        frame_id="f1",
        frame_width=800,
        frame_height=600,
        element_results={
            "equipment.result_item": _det("equipment.result_item", BoundingBox(120, 120, 40, 40))
        },
    )
    eq_comp = GameStateSnapshot(
        state=GameScreenState.EQUIPMENT_COMPARISON,
        reason="comp",
        session_id="s1",
        frame_id="f1",
        frame_width=800,
        frame_height=600,
        element_results={"equipment.equip_button": _det("equipment.equip_button")},
        indicator_result=IndicatorAnalysisResult(
            ArrowClassification.UPGRADE,
            0.4,
            0.0,
            0.9,
            0.0,
            "Seta verde",
            region_used=BoundingBox(10, 10, 20, 20),
        ),
    )

    # Defeito 1: max_cycles=1, forge produces eq_found, cycle=1 -> must STILL evaluate & equip eq_found!
    opt_20 = HammerOptionCandidate(
        "20 martelos",
        20,
        BoundingBox(90, 100, 60, 24),
        True,
        "ok",
        OptionAvailability.AVAILABLE,
        0.9,
    )
    menu_hammers_open = GameStateSnapshot(
        state=GameScreenState.AUTO_FORGE_MENU,
        reason="open",
        session_id="s1",
        frame_id="f1",
        frame_width=800,
        frame_height=600,
        element_results={
            "forge.auto_dialog": _det("forge.auto_dialog"),
            "forge.hammer_options_region": _det(
                "forge.hammer_options_region", BoundingBox(90, 90, 60, 80)
            ),
            "forge.start_button": _det("forge.start_button"),
        },
        rarity_result=RarityRecognitionResult(
            RaritySelectorState.DESIRED_SELECTED, "rarity.legendary", "Lendário"
        ),
        hammer_result=HammerRecognitionResult(
            None,
            False,
            False,
            20,
            "open",
            selector_box=BoundingBox(50, 50, 40, 20),
            options_region_box=BoundingBox(90, 90, 60, 80),
            is_dropdown_open=True,
            options=(opt_20,),
        ),
    )
    menu_hammers_closed = GameStateSnapshot(
        state=GameScreenState.AUTO_FORGE_MENU,
        reason="closed",
        session_id="s1",
        frame_id="f1",
        frame_width=800,
        frame_height=600,
        element_results={
            "forge.auto_dialog": _det("forge.auto_dialog"),
            "forge.hammer_selector": _det("forge.hammer_selector"),
            "forge.start_button": _det("forge.start_button"),
        },
        rarity_result=RarityRecognitionResult(
            RaritySelectorState.DESIRED_SELECTED, "rarity.legendary", "Lendário"
        ),
        hammer_result=HammerRecognitionResult(
            None, False, False, 20, "closed", selector_box=BoundingBox(50, 50, 40, 20)
        ),
    )
    no_res = GameStateSnapshot(
        state=GameScreenState.NO_RESOURCES,
        reason="empty",
        session_id="s1",
        frame_id="f5",
        frame_width=800,
        frame_height=600,
    )
    wf = ForgeWorkflowEngine(
        detector=_SeqDetector(
            [
                idle,
                menu_hammers_closed,
                menu_hammers_open,
                menu_hammers_closed,
                menu_hammers_closed,
                eq_found,
                eq_found,
                eq_found,
                eq_comp,
                eq_comp,
                idle,
                no_res,
            ]
        ),  # type: ignore[arg-type]
        executor=executor,
        window_manager=wm,  # type: ignore[arg-type]
        emergency_stop=estop,
        capture_with_reason_fn=lambda: (np.zeros((600, 800, 3), dtype=np.uint8), "f1", ""),
        get_window_fn=lambda: win,
        stabilization_delay_s=0.01,
    )
    prof = CalibrationProfile(
        profile_id="p1", name="P1", description="", client_width=800, client_height=600
    )
    auth = AutomationAuthorization(
        mode=ExecutionMode.CONTINUOUS_CYCLE,
        real_execution_authorized=True,
        terms_confirmed=True,
        hammer_consumption_authorized=True,
        require_hotkey=False,
        authorized_profile_id="p1",
        authorized_rarity_id="rarity.legendary",
        authorized_session_id="s1",
        equipment_policy=EquipmentPolicy.AUTO_EQUIP,
        equip_authorized=True,
        max_cycles=1,
    )
    prog_def1 = wf.run_continuous(prof, auth, desired_rarity_id="rarity.legendary")
    assert prog_def1.cycles_completed == 1
    assert prog_def1.equipments_equipped == 1

    # Defeito 2: OBSERVE_ONLY deduplication directly across repeated identical eq_found frames!
    sim.clicks.clear()
    wf_obs = ForgeWorkflowEngine(
        detector=_SeqDetector([eq_found, eq_found, eq_found, eq_found, eq_found]),  # type: ignore[arg-type]
        executor=executor,
        window_manager=wm,  # type: ignore[arg-type]
        emergency_stop=estop,
        capture_with_reason_fn=lambda: (np.zeros((600, 800, 3), dtype=np.uint8), "f1", ""),
        get_window_fn=lambda: win,
        stabilization_delay_s=0.01,
    )
    # Stop after 4 progress emissions
    seen_progs = []

    def _on_prog(p):
        seen_progs.append(p)
        if len(seen_progs) >= 4:
            wf_obs.stop()

    wf_obs._on_progress = _on_prog
    auth_obs = AutomationAuthorization(
        mode=ExecutionMode.CONTINUOUS_CYCLE,
        real_execution_authorized=True,
        terms_confirmed=True,
        require_hotkey=False,
        authorized_profile_id="p1",
        authorized_session_id="s1",
        equipment_policy=EquipmentPolicy.OBSERVE_ONLY,
        max_cycles=1,
    )
    prog_obs = wf_obs.run_continuous(prof, auth_obs)
    assert prog_obs.equipments_found == 1
    assert prog_obs.equipments_waiting == 1
    assert len(sim.clicks) == 0


def test_equipment_post_condition_pauses_on_unknown_or_error_screen() -> None:
    win = _win()
    wm = _StubWM(win)
    estop = EmergencyStopController()
    sim = SimulatedInputBackend()
    executor = ActionExecutor(ClickValidator(AutomationGuard(estop)), InputAdapter(sim))
    comp = GameStateSnapshot(
        state=GameScreenState.EQUIPMENT_COMPARISON,
        reason="comp",
        session_id="s1",
        frame_id="f1",
        frame_width=800,
        frame_height=600,
        element_results={
            "equipment.comparison_indicator_region": _det("equipment.comparison_indicator_region"),
            "equipment.sell_button": _det("equipment.sell_button"),
        },
        indicator_result=IndicatorAnalysisResult(
            ArrowClassification.DOWNGRADE,
            0.0,
            0.4,
            0.0,
            0.9,
            "Seta vermelha",
            region_used=BoundingBox(50, 50, 40, 20),
        ),
    )
    err_after = GameStateSnapshot(
        state=GameScreenState.ERROR_DIALOG,
        reason="Erro",
        session_id="s1",
        frame_id="f2",
        frame_width=800,
        frame_height=600,
    )
    wf = ForgeWorkflowEngine(
        detector=_SeqDetector([comp, comp, err_after]),  # type: ignore[arg-type]
        executor=executor,
        window_manager=wm,  # type: ignore[arg-type]
        emergency_stop=estop,
        capture_with_reason_fn=lambda: (np.zeros((600, 800, 3), dtype=np.uint8), "f1", ""),
        get_window_fn=lambda: win,
        stabilization_delay_s=0.01,
    )
    prof = CalibrationProfile(
        profile_id="p1", name="P1", description="", client_width=800, client_height=600
    )
    auth = AutomationAuthorization(
        mode=ExecutionMode.SIMULATION,
        authorized_profile_id="p1",
        equipment_policy=EquipmentPolicy.AUTO_SELL,
        sell_authorized=True,
    )
    st, reason, _rec, eq, sold, wait = wf.evaluate_and_handle_equipment(prof, auth)
    assert st == WorkflowState.PAUSED
    assert eq == 0 and sold == 0 and wait == 1
    assert "não comprovado" in reason.lower()


def test_mode_readiness_and_corrupted_session_history_backup(tmp_path: Path) -> None:
    rec = RecognitionService(tmp_path / "tpl")
    prof = CalibrationProfile(
        profile_id="p1", name="P1", description="", client_width=800, client_height=600
    )
    rep = assess_forge_readiness(prof, rec, equipment_policy=EquipmentPolicy.AUTO_SELL)
    assert rep.mode_readiness["AUTO_SELL"][0] is False
    assert "Botão Vender" in rep.mode_readiness["AUTO_SELL"][1]

    meta = tmp_path / "meta"
    meta.mkdir()
    bad_file = meta / "automation_sessions.json"
    bad_file.write_text("{CORRUPT_JSON", encoding="utf-8")
    store = SessionHistoryStore(meta)
    from isekai_bot.automation.models import ForgeWorkflowProgress

    store.append_progress(
        ForgeWorkflowProgress(
            run_id="r1", mode=ExecutionMode.SIMULATION, state=WorkflowState.COMPLETED
        ),
        started_at="2026-12-19T12:00:00",
        profile_id="p1",
        rarity_id=None,
    )
    backups = list(meta.glob("automation_sessions.corrupt.*.json"))
    assert len(backups) == 1
    assert json.loads(bad_file.read_text(encoding="utf-8"))[0]["run_id"] == "r1"


def test_exporter_includes_packaging_spec_and_build_script(tmp_path: Path) -> None:
    res = export_review_package(
        ExportReviewOptions(
            release="R0.1.0-Z.1",
            output_dir=tmp_path / "out",
            run_checks=False,
        )
    )
    assert res.validated is True
    extract_dir = tmp_path / "extracted"
    with zipfile.ZipFile(res.zip_path, "r") as zf:
        zf.extractall(extract_dir)
    assert (extract_dir / "packaging" / "isekai_bot.spec").is_file()
    assert (extract_dir / "scripts" / "build-exe.ps1").is_file()
