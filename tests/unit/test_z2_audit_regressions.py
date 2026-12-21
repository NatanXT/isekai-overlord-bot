"""Regression and UI callback tests for R0.1.0-Z.2 audit findings."""

from __future__ import annotations

import queue
from datetime import datetime
from pathlib import Path
from tkinter import filedialog

import customtkinter as ctk
import cv2
import numpy as np

from isekai_bot.automation.action_executor import ActionExecutor
from isekai_bot.automation.click_validation import ClickValidator
from isekai_bot.automation.forge_workflow import ForgeWorkflowEngine
from isekai_bot.automation.input_adapter import InputAdapter, SimulatedInputBackend
from isekai_bot.automation.models import EquipmentPolicy, ExecutionMode, WorkflowState
from isekai_bot.core.config import StorageSettings
from isekai_bot.core.paths import ensure_directories, resolve_app_paths
from isekai_bot.platform.windows.window_models import (
    MonitorInfo,
    WindowGeometry,
    WindowIdentity,
    WindowInfo,
    WindowState,
)
from isekai_bot.safety.automation_guard import AutomationAuthorization, AutomationGuard
from isekai_bot.safety.emergency_stop import EmergencyStopController
from isekai_bot.ui.components.calibration_panel import CalibrationPanel
from isekai_bot.ui.components.custom_dialogs import CustomConfirmDialog
from isekai_bot.ui.components.recognition_panel import RecognitionPanel
from isekai_bot.ui.controllers.calibration_controller import CalibrationController
from isekai_bot.ui.controllers.recognition_controller import RecognitionController
from isekai_bot.ui.theme.tokens import DARK_TOKENS
from isekai_bot.vision.calibration.calibration_service import CalibrationService
from isekai_bot.vision.calibration.models import CalibrationProfile
from isekai_bot.vision.capture_storage import CaptureStorageManager
from isekai_bot.vision.recognition.color_analyzer import ColorAnalyzer
from isekai_bot.vision.recognition.decision_engine import DecisionEngine
from isekai_bot.vision.recognition.game_state_detector import GameStateDetector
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


def test_total_hammer_budget_prevents_second_20_hammer_forge_when_limit_25() -> None:
    win = _win()
    wm = _StubWM(win)
    estop = EmergencyStopController()
    sim = SimulatedInputBackend()
    executor = ActionExecutor(ClickValidator(AutomationGuard(estop)), InputAdapter(sim))

    opt_20 = HammerOptionCandidate(
        "20 martelos",
        20,
        BoundingBox(90, 100, 60, 24),
        True,
        "ok",
        OptionAvailability.AVAILABLE,
        0.9,
    )
    idle = GameStateSnapshot(
        state=GameScreenState.FORGE_IDLE,
        reason="idle",
        session_id="s1",
        frame_id="f1",
        frame_width=800,
        frame_height=600,
        element_results={"forge.auto_button": _det("forge.auto_button")},
    )
    menu_closed = GameStateSnapshot(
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
    menu_open = GameStateSnapshot(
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
    loading = GameStateSnapshot(
        state=GameScreenState.LOADING,
        reason="loading",
        session_id="s1",
        frame_id="f1",
        frame_width=800,
        frame_height=600,
    )
    eq_found = GameStateSnapshot(
        state=GameScreenState.EQUIPMENT_FOUND,
        reason="found",
        session_id="s1",
        frame_id="f1",
        frame_width=800,
        frame_height=600,
        element_results={"equipment.result_item": _det("equipment.result_item")},
    )
    eq_comp = GameStateSnapshot(
        state=GameScreenState.EQUIPMENT_COMPARISON,
        reason="comp",
        session_id="s1",
        frame_id="f1",
        frame_width=800,
        frame_height=600,
        element_results={
            "equipment.comparison_indicator_region": _det("equipment.comparison_indicator_region"),
            "equipment.equip_button": _det("equipment.equip_button"),
        },
        indicator_result=IndicatorAnalysisResult(
            ArrowClassification.UPGRADE,
            0.4,
            0.0,
            0.9,
            0.0,
            "Seta verde",
            region_used=BoundingBox(50, 50, 40, 20),
        ),
    )

    wf = ForgeWorkflowEngine(
        detector=_SeqDetector(
            [
                idle,  # cycle 1 check
                idle,  # run() start -> OPEN_AUTO
                menu_closed,  # OPEN_HAMMER_SELECTOR
                menu_open,  # SELECT_HAMMER_OPTION (20)
                menu_closed,  # confirm_hammers
                menu_closed,  # mandatory pre-START_FORGE
                loading,  # poll 1 after START_FORGE
                eq_found,  # poll 2 after START_FORGE -> confirmed!
                eq_found,  # cycle loop sees eq_found
                eq_found,  # evaluate_and_handle_equipment -> OPEN_EQUIPMENT
                eq_comp,  # EQUIP_ITEM
                idle,  # post-equip valid
                idle,  # cycle 2 check (remaining budget = 5)
                idle,  # run() start -> OPEN_AUTO
                menu_closed,  # OPEN_HAMMER_SELECTOR
                menu_open,  # sees only opt_20 > remaining_budget(5) -> PAUSED!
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
        max_cycles=5,
        max_total_hammers=25,
    )
    prog = wf.run_continuous(prof, auth, desired_rarity_id="rarity.legendary")
    assert prog.forges_confirmed == 1
    assert prog.hammers_consumed == 20
    assert prog.hammers_consumed <= 25
    assert prog.state == WorkflowState.PAUSED


def test_cross_screen_dedup_between_equipment_found_and_comparison() -> None:
    win = _win()
    wm = _StubWM(win)
    estop = EmergencyStopController()
    sim = SimulatedInputBackend()
    executor = ActionExecutor(ClickValidator(AutomationGuard(estop)), InputAdapter(sim))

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
        frame_id="f2",
        frame_width=800,
        frame_height=600,
        indicator_result=IndicatorAnalysisResult(
            ArrowClassification.UPGRADE, 0.4, 0.0, 0.9, 0.0, "Seta verde"
        ),
    )

    wf = ForgeWorkflowEngine(
        detector=_SeqDetector([eq_found, eq_comp, eq_comp]),  # type: ignore[arg-type]
        executor=executor,
        window_manager=wm,  # type: ignore[arg-type]
        emergency_stop=estop,
        capture_with_reason_fn=lambda: (np.zeros((600, 800, 3), dtype=np.uint8), "f1", ""),
        get_window_fn=lambda: win,
        stabilization_delay_s=0.01,
    )
    seen = []

    def _on_prog(p):
        seen.append(p)
        if len(seen) >= 3:
            wf.stop()

    wf._on_progress = _on_prog
    prof = CalibrationProfile(
        profile_id="p1", name="P1", description="", client_width=800, client_height=600
    )
    auth = AutomationAuthorization(
        mode=ExecutionMode.CONTINUOUS_CYCLE,
        real_execution_authorized=True,
        terms_confirmed=True,
        require_hotkey=False,
        authorized_profile_id="p1",
        authorized_session_id="s1",
        equipment_policy=EquipmentPolicy.OBSERVE_ONLY,
    )
    prog = wf.run_continuous(prof, auth)
    assert prog.equipments_found == 1
    assert prog.equipments_waiting == 1
    assert len(sim.clicks) == 0


def test_replay_offline_ui_callback_uses_real_contracts(
    tmp_path: Path, ctk_root: ctk.CTk, monkeypatch
) -> None:
    paths = resolve_app_paths(bootstrap_dir=tmp_path / "b", data_root=tmp_path / "d")
    ensure_directories(paths)
    cal = CalibrationService(paths)
    prof = cal.create_profile("ReplayTest", client_width=320, client_height=240)
    img_path = tmp_path / "sample.png"
    cv2.imwrite(str(img_path), np.zeros((240, 320, 3), dtype=np.uint8))

    rec_svc = RecognitionService(paths.calibration_templates_dir, cal.catalog)
    ctrl = RecognitionController(
        rec_svc, GameStateDetector(rec_svc, ColorAnalyzer()), DecisionEngine(), queue.Queue()
    )
    top = ctk.CTkToplevel(ctk_root)
    toasts: list[tuple[str, str]] = []
    panel = RecognitionPanel(
        top,
        tokens=DARK_TOKENS,
        controller=ctrl,
        calibration_service=cal,
        get_active_profile=lambda: prof,
        get_connected_window=lambda: None,
        capture_live_bgr=lambda: None,
        capture_live_with_reason=lambda: (None, None, "offline"),
        get_session_id=lambda: "",
        on_toast=lambda m, lvl: toasts.append((m, lvl)),
    )
    dialogs: list[tuple[str, str]] = []
    monkeypatch.setattr(filedialog, "askopenfilenames", lambda **_kw: (str(img_path),))
    monkeypatch.setattr(
        CustomConfirmDialog,
        "ask_confirm",
        staticmethod(lambda _p, _t, title, body, **_kw: dialogs.append((title, body)) or True),
    )

    panel._on_replay_files()
    assert len(dialogs) == 1
    assert "Replay Offline (1 quadro(s))" in dialogs[0][0]
    assert "sample.png" in dialogs[0][1]
    top.destroy()


def test_guided_wizard_syncs_with_operational_rarity_and_policy(
    tmp_path: Path, ctk_root: ctk.CTk
) -> None:
    paths = resolve_app_paths(bootstrap_dir=tmp_path / "b", data_root=tmp_path / "d")
    ensure_directories(paths)
    cal = CalibrationService(paths)
    prof = cal.create_profile("SyncTest", client_width=400, client_height=300)
    ctrl = CalibrationController(
        cal, CaptureStorageManager(paths, StorageSettings()), ui_queue=queue.Queue()
    )
    ctrl._active_profile = prof

    top = ctk.CTkToplevel(ctk_root)
    toasts: list[tuple[str, str]] = []
    panel = CalibrationPanel(
        top,
        tokens=DARK_TOKENS,
        controller=ctrl,
        notify_toast=lambda m, lvl: toasts.append((m, lvl)),
        get_desired_rarity_id=lambda: "rarity.sacred",
        get_equipment_policy=lambda: EquipmentPolicy.OBSERVE_ONLY,
    )
    # Even if forge.auto_button is calibrated, let's verify rarity.sacred is prioritized via source of truth
    from isekai_bot.vision.calibration.guided_wizard import GuidedCalibrationWizard

    wizard = GuidedCalibrationWizard(cal.catalog)
    missing_eq = wizard.missing_for_feature(
        prof, "Avaliar equipamentos", equipment_policy=EquipmentPolicy.OBSERVE_ONLY.value
    )
    assert missing_eq == ["equipment.result_item"]
    missing_rar = wizard.missing_for_feature(
        prof, "Configurar raridade", desired_rarity_id="rarity.sacred"
    )
    assert "rarity.sacred" in missing_rar
    assert "rarity.legendary" not in missing_rar

    panel._on_guided_wizard()
    assert toasts and toasts[-1][1] == "info"
    top.destroy()
