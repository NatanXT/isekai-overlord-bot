"""Regression tests for R0.1.0-Z.3 final stabilization and operational readiness."""

from __future__ import annotations

import queue
from datetime import datetime
from pathlib import Path

import customtkinter as ctk
import numpy as np
import pytest

from isekai_bot.automation.action_executor import ActionExecutor
from isekai_bot.automation.click_validation import ClickValidator
from isekai_bot.automation.forge_workflow import ForgeWorkflowEngine
from isekai_bot.automation.input_adapter import InputAdapter, SimulatedInputBackend
from isekai_bot.automation.models import (
    AutomationActionType,
    EquipmentPolicy,
    ExecutionMode,
    StepStatus,
    WorkflowState,
)
from isekai_bot.core.exceptions import SafetyGuardError
from isekai_bot.core.paths import ensure_directories, resolve_app_paths
from isekai_bot.platform.windows.window_manager import WindowManager
from isekai_bot.platform.windows.window_models import (
    MonitorInfo,
    WindowGeometry,
    WindowIdentity,
    WindowInfo,
    WindowState,
)
from isekai_bot.safety.automation_guard import AutomationAuthorization, AutomationGuard
from isekai_bot.safety.emergency_stop import EmergencyStopController
from isekai_bot.ui.components.automation_panel import AutomationPanel
from isekai_bot.ui.controllers.automation_controller import AutomationController
from isekai_bot.ui.theme.tokens import DARK_TOKENS
from isekai_bot.vision.calibration.models import CalibrationProfile
from isekai_bot.vision.recognition.color_analyzer import ColorAnalyzer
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


def test_invalid_budget_values_blocked_in_ui_and_guard(tmp_path: Path, ctk_root: ctk.CTk) -> None:
    paths = resolve_app_paths(bootstrap_dir=tmp_path / "b", data_root=tmp_path / "d")
    ensure_directories(paths)
    rec = RecognitionService(paths.calibration_templates_dir)
    ctrl = AutomationController(
        recognition_service=rec,
        state_detector=GameStateDetector(rec, ColorAnalyzer()),
        window_manager=WindowManager(),
        capture_with_reason_fn=lambda: (None, None, ""),
        get_window_fn=_win,
        ui_queue=queue.Queue(),
    )
    prof = CalibrationProfile(
        profile_id="p1", name="P1", description="", client_width=800, client_height=600
    )
    top = ctk.CTkToplevel(ctk_root)
    toasts: list[tuple[str, str]] = []
    panel = AutomationPanel(
        top,
        tokens=DARK_TOKENS,
        controller=ctrl,
        get_active_profile=lambda: prof,
        get_connected_window=_win,
        stop_monitoring_if_active=lambda: None,
        on_toast=lambda m, lvl: toasts.append((m, lvl)),
    )
    panel._real_auth_var.set(True)
    for bad_val in ("0", "-5", "abc"):
        toasts.clear()
        panel._max_total_hammers_var.set(bad_val)
        panel._on_run_forge_once()
        assert toasts and toasts[-1][1] == "error"
        assert "inválido" in toasts[-1][0].lower()

    top.destroy()
    ctrl.shutdown()

    guard = AutomationGuard(EmergencyStopController())
    bad_auth = AutomationAuthorization(
        mode=ExecutionMode.SINGLE_FORGE_RUN,
        real_execution_authorized=True,
        terms_confirmed=True,
        hammer_consumption_authorized=True,
        require_hotkey=False,
        max_total_hammers=0,
    )
    with pytest.raises(SafetyGuardError, match="Orçamento total"):
        guard.assert_action_authorized(AutomationActionType.OPEN_AUTO, bad_auth, is_paused=False)


def test_single_run_respects_total_budget_and_reserves_on_inconclusive() -> None:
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
    opt_50 = HammerOptionCandidate(
        "50 martelos",
        50,
        BoundingBox(90, 130, 60, 24),
        True,
        "ok",
        OptionAvailability.AVAILABLE,
        0.9,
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
            50,
            "open",
            selector_box=BoundingBox(50, 50, 40, 20),
            options_region_box=BoundingBox(90, 90, 60, 80),
            is_dropdown_open=True,
            options=(opt_20, opt_50),
        ),
    )
    menu_closed_20 = GameStateSnapshot(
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
    prof = CalibrationProfile(
        profile_id="p1", name="P1", description="", client_width=800, client_height=600
    )

    # Single run with max_total_hammers=25 picks 20 (never 50), reserves 20, and keeps reservation if START_FORGE is inconclusive!
    wf = ForgeWorkflowEngine(
        detector=_SeqDetector([menu_open, menu_closed_20, menu_closed_20, menu_closed_20]),  # type: ignore[arg-type]
        executor=executor,
        window_manager=wm,  # type: ignore[arg-type]
        emergency_stop=estop,
        capture_with_reason_fn=lambda: (np.zeros((600, 800, 3), dtype=np.uint8), "f1", ""),
        get_window_fn=lambda: win,
        stabilization_delay_s=0.01,
    )
    auth = AutomationAuthorization(
        mode=ExecutionMode.SINGLE_FORGE_RUN,
        real_execution_authorized=True,
        terms_confirmed=True,
        hammer_consumption_authorized=True,
        require_hotkey=False,
        authorized_profile_id="p1",
        authorized_rarity_id="rarity.legendary",
        authorized_session_id="s1",
        max_total_hammers=25,
    )
    prog = wf.run(prof, auth, desired_rarity_id="rarity.legendary")
    assert prog.state == WorkflowState.PAUSED
    assert prog.steps["confirm_started"] == StepStatus.INCONCLUSIVE
    assert prog.hammers_reserved == 20
    assert prog.hammers_consumed == 0


def test_legacy_max_button_blocked_with_limit_and_ambiguous_quantity_blocked() -> None:
    win = _win()
    wm = _StubWM(win)
    estop = EmergencyStopController()
    sim = SimulatedInputBackend()
    executor = ActionExecutor(ClickValidator(AutomationGuard(estop)), InputAdapter(sim))
    prof = CalibrationProfile(
        profile_id="p1", name="P1", description="", client_width=800, client_height=600
    )

    menu_legacy = GameStateSnapshot(
        state=GameScreenState.AUTO_FORGE_MENU,
        reason="legacy",
        session_id="s1",
        frame_id="f1",
        frame_width=800,
        frame_height=600,
        element_results={
            "forge.auto_dialog": _det("forge.auto_dialog"),
            "forge.hammer_max_button": _det("forge.hammer_max_button"),
            "forge.start_button": _det("forge.start_button"),
        },
        rarity_result=RarityRecognitionResult(
            RaritySelectorState.DESIRED_SELECTED, "rarity.legendary", "Lendário"
        ),
        hammer_result=HammerRecognitionResult(None, True, False, None, "no numeric read"),
    )
    wf = ForgeWorkflowEngine(
        detector=_SeqDetector([menu_legacy]),  # type: ignore[arg-type]
        executor=executor,
        window_manager=wm,  # type: ignore[arg-type]
        emergency_stop=estop,
        capture_with_reason_fn=lambda: (np.zeros((600, 800, 3), dtype=np.uint8), "f1", ""),
        get_window_fn=lambda: win,
        stabilization_delay_s=0.01,
    )
    auth = AutomationAuthorization(
        mode=ExecutionMode.SINGLE_FORGE_RUN,
        real_execution_authorized=True,
        terms_confirmed=True,
        hammer_consumption_authorized=True,
        require_hotkey=False,
        authorized_profile_id="p1",
        authorized_rarity_id="rarity.legendary",
        authorized_session_id="s1",
        max_total_hammers=20,
    )
    prog = wf.run(
        prof, auth, desired_rarity_id="rarity.legendary", auto_confirm_hammers_for_test=True
    )
    assert prog.state == WorkflowState.PAUSED
    assert "legado" in prog.reason.lower()
    assert len(sim.clicks) == 0


def test_inconsistent_indicator_across_frames_and_inconclusive_post_action() -> None:
    win = _win()
    wm = _StubWM(win)
    estop = EmergencyStopController()
    sim = SimulatedInputBackend()
    executor = ActionExecutor(ClickValidator(AutomationGuard(estop)), InputAdapter(sim))
    prof = CalibrationProfile(
        profile_id="p1", name="P1", description="", client_width=800, client_height=600
    )

    comp_up = GameStateSnapshot(
        state=GameScreenState.EQUIPMENT_COMPARISON,
        reason="up",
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
    comp_down = GameStateSnapshot(
        state=GameScreenState.EQUIPMENT_COMPARISON,
        reason="down",
        session_id="s1",
        frame_id="f2",
        frame_width=800,
        frame_height=600,
        element_results={
            "equipment.comparison_indicator_region": _det("equipment.comparison_indicator_region"),
            "equipment.equip_button": _det("equipment.equip_button"),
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
    unknown_after = GameStateSnapshot(
        state=GameScreenState.UNKNOWN,
        reason="unknown",
        session_id="s1",
        frame_id="f3",
        frame_width=800,
        frame_height=600,
    )
    auth = AutomationAuthorization(
        mode=ExecutionMode.SIMULATION,
        authorized_profile_id="p1",
        equipment_policy=EquipmentPolicy.AUTO_EQUIP,
        equip_authorized=True,
    )

    # 1. Inconsistent indicator across 2 consecutive frames -> pauses with 0 clicks
    wf_inc = ForgeWorkflowEngine(
        detector=_SeqDetector([comp_up, comp_down]),  # type: ignore[arg-type]
        executor=executor,
        window_manager=wm,  # type: ignore[arg-type]
        emergency_stop=estop,
        capture_with_reason_fn=lambda: (np.zeros((600, 800, 3), dtype=np.uint8), "f1", ""),
        get_window_fn=lambda: win,
        stabilization_delay_s=0.01,
    )
    st, reason, _rec, eq, sold, wait = wf_inc.evaluate_and_handle_equipment(prof, auth)
    assert st == WorkflowState.PAUSED
    assert "inconsistente" in reason.lower()
    assert eq == 0 and sold == 0 and wait == 1
    assert len(sim.clicks) == 0

    # 2. Consistent indicator -> 1 click -> UNKNOWN after -> paused, 0 equipped, no retry
    wf_unk = ForgeWorkflowEngine(
        detector=_SeqDetector([comp_up, comp_up, unknown_after]),  # type: ignore[arg-type]
        executor=executor,
        window_manager=wm,  # type: ignore[arg-type]
        emergency_stop=estop,
        capture_with_reason_fn=lambda: (np.zeros((600, 800, 3), dtype=np.uint8), "f1", ""),
        get_window_fn=lambda: win,
        stabilization_delay_s=0.01,
    )
    st2, reason2, _rec2, eq2, sold2, wait2 = wf_unk.evaluate_and_handle_equipment(prof, auth)
    assert st2 == WorkflowState.PAUSED
    assert "não comprovado" in reason2.lower()
    assert eq2 == 0 and sold2 == 0 and wait2 == 1
    assert len(sim.clicks) == 1
