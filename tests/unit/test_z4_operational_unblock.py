"""Operational unblock and regression tests for R0.1.0-Z.4."""

from __future__ import annotations

import queue
from datetime import datetime
from pathlib import Path

import customtkinter as ctk
import cv2
import numpy as np

from isekai_bot.automation.action_executor import ActionExecutor
from isekai_bot.automation.click_validation import ClickValidator
from isekai_bot.automation.forge_workflow import ForgeWorkflowEngine, assess_forge_readiness
from isekai_bot.automation.input_adapter import InputAdapter, SimulatedInputBackend
from isekai_bot.automation.models import ExecutionMode, WorkflowState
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
from isekai_bot.ui.components.custom_dialogs import CustomConfirmDialog
from isekai_bot.ui.controllers.automation_controller import AutomationController
from isekai_bot.ui.theme.tokens import DARK_TOKENS
from isekai_bot.vision.calibration.calibration_service import (
    CalibrationService,
    compute_image_source_id,
)
from isekai_bot.vision.calibration.models import CalibrationProfile
from isekai_bot.vision.recognition.color_analyzer import ColorAnalyzer
from isekai_bot.vision.recognition.game_state_detector import GameStateDetector
from isekai_bot.vision.recognition.models import (
    BoundingBox,
    ElementRecognitionResult,
    GameScreenState,
    GameStateSnapshot,
    HammerRecognitionResult,
    RarityRecognitionResult,
    RaritySelectorState,
    RecognitionStatus,
)
from isekai_bot.vision.recognition.recognition_service import RecognitionService


def _win(focused: bool = True) -> WindowInfo:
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
        state=WindowState(True, False, focused, True),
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


def test_test_open_auto_enabled_with_only_two_refs_and_updates_on_save(
    tmp_path: Path, ctk_root: ctk.CTk, monkeypatch
) -> None:
    paths = resolve_app_paths(bootstrap_dir=tmp_path / "b", data_root=tmp_path / "d")
    ensure_directories(paths)
    cal = CalibrationService(paths)
    prof = cal.create_profile("Z4Test", client_width=400, client_height=300)
    img = np.full((300, 400, 3), 30, dtype=np.uint8)
    cv2.rectangle(img, (20, 20), (80, 60), (100, 200, 50), -1)
    cv2.rectangle(img, (100, 20), (220, 80), (50, 120, 200), -1)
    src_id = compute_image_source_id(img)

    rec = RecognitionService(paths.calibration_templates_dir, cal.catalog)
    # Initially missing both
    rep0 = assess_forge_readiness(prof, rec)
    assert rep0.test_open_auto_ready is False
    assert "Botão Auto" in rep0.test_open_auto_reason

    # Save ONLY forge.auto_button and forge.auto_dialog (no rarities, hammers, or equipment)
    cal.save_new_reference(prof, "forge.auto_button", img, 20, 20, 60, 40, src_id)
    cal.save_new_reference(prof, "forge.auto_dialog", img, 100, 20, 120, 60, src_id)
    rep1 = assess_forge_readiness(prof, rec)
    assert rep1.test_open_auto_ready is True
    assert rep1.single_forge_ready is False
    assert "Seletor de martelos" in rep1.single_forge_reason

    # Legacy hammer_max_button must NEVER satisfy single_forge_ready
    cal.save_new_reference(prof, "forge.hammer_max_button", img, 10, 100, 40, 20, src_id)
    rep2 = assess_forge_readiness(prof, rec)
    assert rep2.single_forge_ready is False

    # UI: Testar abertura do Auto button is in main controls and enabled!
    ctrl = AutomationController(
        recognition_service=rec,
        state_detector=GameStateDetector(rec, ColorAnalyzer()),
        window_manager=WindowManager(),
        capture_with_reason_fn=lambda: (None, None, ""),
        get_window_fn=lambda: _win(True),
        ui_queue=queue.Queue(),
    )
    ctrl.emergency_stop._hotkey_registered = True
    top = ctk.CTkToplevel(ctk_root)
    panel = AutomationPanel(
        top,
        tokens=DARK_TOKENS,
        controller=ctrl,
        get_active_profile=lambda: prof,
        get_connected_window=lambda: _win(True),
        stop_monitoring_if_active=lambda: None,
        on_toast=lambda _m, _l: None,
    )
    panel._real_auth_var.set(True)
    panel._on_readiness_updated(rep1)
    assert panel._btn_test_auto.cget("state") == "normal"
    assert panel._btn_run_once.cget("state") == "disabled"

    started_modes: list[ExecutionMode] = []
    monkeypatch.setattr(CustomConfirmDialog, "ask_confirm", staticmethod(lambda *_a, **_kw: True))
    monkeypatch.setattr(
        ctrl,
        "start_workflow",
        lambda **kw: started_modes.append(kw["auth"].mode) or True,
    )
    panel._on_test_open_auto()
    assert started_modes == [ExecutionMode.TEST_OPEN_AUTO]
    top.destroy()
    ctrl.shutdown()


def test_open_auto_already_open_zero_clicks_and_focus_timeout() -> None:
    win_focused = _win(True)
    wm = _StubWM(win_focused)
    estop = EmergencyStopController()
    sim = SimulatedInputBackend()
    executor = ActionExecutor(ClickValidator(AutomationGuard(estop)), InputAdapter(sim))
    prof = CalibrationProfile(
        profile_id="p1", name="P1", description="", client_width=800, client_height=600
    )

    s_open = GameStateSnapshot(
        state=GameScreenState.AUTO_FORGE_MENU,
        reason="open",
        session_id="s1",
        frame_id="f1",
        frame_width=800,
        frame_height=600,
        element_results={"forge.auto_dialog": _det("forge.auto_dialog")},
    )
    wf = ForgeWorkflowEngine(
        detector=_SeqDetector([s_open]),  # type: ignore[arg-type]
        executor=executor,
        window_manager=wm,  # type: ignore[arg-type]
        emergency_stop=estop,
        capture_with_reason_fn=lambda: (np.zeros((600, 800, 3), dtype=np.uint8), "f1", ""),
        get_window_fn=lambda: win_focused,
        stabilization_delay_s=0.01,
    )
    auth = AutomationAuthorization(
        mode=ExecutionMode.TEST_OPEN_AUTO,
        real_execution_authorized=True,
        terms_confirmed=True,
        require_hotkey=False,
        authorized_profile_id="p1",
        authorized_session_id="s1",
    )
    prog = wf.run(prof, auth)
    assert prog.state == WorkflowState.COMPLETED
    assert len(sim.clicks) == 0

    # Focus timeout without clicks
    wm_unfocused = _StubWM(_win(False))
    wf_to = ForgeWorkflowEngine(
        detector=_SeqDetector([s_open]),  # type: ignore[arg-type]
        executor=executor,
        window_manager=wm_unfocused,  # type: ignore[arg-type]
        emergency_stop=estop,
        capture_with_reason_fn=lambda: (np.zeros((600, 800, 3), dtype=np.uint8), "f1", ""),
        get_window_fn=lambda: _win(False),
        stabilization_delay_s=0.01,
        focus_wait_timeout_s=0.2,
    )
    prog_to = wf_to.run(prof, auth)
    assert prog_to.state == WorkflowState.TIMEOUT
    assert len(sim.clicks) == 0


def test_legacy_hammer_audit_scenario_5_limit_4_initial_20_after_is_blocked() -> None:
    win = _win(True)
    wm = _StubWM(win)
    estop = EmergencyStopController()
    sim = SimulatedInputBackend()
    executor = ActionExecutor(ClickValidator(AutomationGuard(estop)), InputAdapter(sim))
    prof = CalibrationProfile(
        profile_id="p1", name="P1", description="", client_width=800, client_height=600
    )

    s_4 = GameStateSnapshot(
        state=GameScreenState.AUTO_FORGE_MENU,
        reason="legacy 4",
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
        hammer_result=HammerRecognitionResult(None, True, False, 4, "initial 4"),
    )
    wf = ForgeWorkflowEngine(
        detector=_SeqDetector([s_4]),  # type: ignore[arg-type]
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
        max_hammer_limit=5,
    )
    prog = wf.run(
        prof, auth, desired_rarity_id="rarity.legendary", auto_confirm_hammers_for_test=True
    )
    assert prog.state == WorkflowState.PAUSED
    assert "legado" in prog.reason.lower()
    assert prog.hammers_reserved == 0
    assert len(sim.clicks) == 0


def test_legacy_hammer_blocked_unconditionally_when_real_backend_enabled(monkeypatch) -> None:
    win = _win(True)
    wm = _StubWM(win)
    estop = EmergencyStopController()
    sim = SimulatedInputBackend()
    executor = ActionExecutor(ClickValidator(AutomationGuard(estop)), InputAdapter(sim))
    monkeypatch.setattr(type(executor), "is_real_backend_enabled", property(lambda _s: True))
    prof = CalibrationProfile(
        profile_id="p1", name="P1", description="", client_width=800, client_height=600
    )

    s_legacy = GameStateSnapshot(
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
        hammer_result=HammerRecognitionResult(None, True, False, 20, "legacy 20"),
    )
    wf = ForgeWorkflowEngine(
        detector=_SeqDetector([s_legacy]),  # type: ignore[arg-type]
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
    )
    prog = wf.run(
        prof, auth, desired_rarity_id="rarity.legendary", auto_confirm_hammers_for_test=True
    )
    assert prog.state == WorkflowState.PAUSED
    assert "desabilitado para execução real" in prog.reason.lower()
    assert len(sim.clicks) == 0
