"""Unit tests for R0.1.0-E equipment evaluation, policies, and safety guards."""

from __future__ import annotations

import time
from datetime import datetime
from pathlib import Path

import numpy as np

from isekai_bot.automation.action_executor import ActionExecutor
from isekai_bot.automation.click_validation import ClickValidator
from isekai_bot.automation.forge_workflow import ForgeWorkflowEngine
from isekai_bot.automation.input_adapter import InputAdapter, SimulatedInputBackend
from isekai_bot.automation.models import EquipmentPolicy, ExecutionMode, WorkflowState
from isekai_bot.core.paths import AppPaths, ensure_directories, resolve_app_paths
from isekai_bot.platform.windows.window_models import (
    MonitorInfo,
    WindowGeometry,
    WindowIdentity,
    WindowInfo,
    WindowState,
)
from isekai_bot.safety.automation_guard import AutomationAuthorization, AutomationGuard
from isekai_bot.safety.emergency_stop import EmergencyStopController
from isekai_bot.vision.calibration.models import CalibrationProfile
from isekai_bot.vision.recognition.models import (
    ArrowClassification,
    BoundingBox,
    ElementRecognitionResult,
    GameScreenState,
    GameStateSnapshot,
    IndicatorAnalysisResult,
    RecognitionStatus,
)


def _make_paths(root: Path) -> AppPaths:
    paths = resolve_app_paths(bootstrap_dir=root / "bootstrap", data_root=root / "data")
    ensure_directories(paths)
    return paths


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


def _build_engine(
    tmp_path: Path, snaps: list[GameStateSnapshot]
) -> tuple[ForgeWorkflowEngine, SimulatedInputBackend]:
    _make_paths(tmp_path)
    win = _win()
    wm = _StubWM(win)
    estop = EmergencyStopController()
    sim = SimulatedInputBackend()
    executor = ActionExecutor(
        validator=ClickValidator(AutomationGuard(estop)),
        input_adapter=InputAdapter(sim),
    )
    engine = ForgeWorkflowEngine(
        detector=_SeqDetector(snaps),  # type: ignore[arg-type]
        executor=executor,
        window_manager=wm,  # type: ignore[arg-type]
        emergency_stop=estop,
        capture_with_reason_fn=lambda: (np.zeros((600, 800, 3), dtype=np.uint8), "f1", ""),
        get_window_fn=lambda: win,
        stabilization_delay_s=0.0,
    )
    return engine, sim


def _comp_snap(classification: ArrowClassification) -> GameStateSnapshot:
    return GameStateSnapshot(
        state=GameScreenState.EQUIPMENT_COMPARISON,
        reason="Comparação",
        session_id="s1",
        frame_id="f1",
        frame_width=800,
        frame_height=600,
        element_results={
            "equipment.equip_button": _det("equipment.equip_button", BoundingBox(100, 300, 80, 30)),
            "equipment.sell_button": _det("equipment.sell_button", BoundingBox(220, 300, 80, 30)),
        },
        indicator_result=IndicatorAnalysisResult(
            classification=classification,
            green_ratio=0.4 if classification == ArrowClassification.UPGRADE else 0.0,
            red_ratio=0.4 if classification == ArrowClassification.DOWNGRADE else 0.0,
            up_score=0.9 if classification == ArrowClassification.UPGRADE else 0.0,
            down_score=0.9 if classification == ArrowClassification.DOWNGRADE else 0.0,
            reason="Seta confirmada",
        ),
    )


def _idle_snap() -> GameStateSnapshot:
    return GameStateSnapshot(
        state=GameScreenState.FORGE_IDLE,
        reason="Forja ociosa",
        session_id="s1",
        frame_id="f2",
        frame_width=800,
        frame_height=600,
    )


def test_equipment_upgrade_equips_when_authorized(tmp_path: Path) -> None:
    snaps = [
        _comp_snap(ArrowClassification.UPGRADE),
        _comp_snap(ArrowClassification.UPGRADE),
        _idle_snap(),
    ]
    engine, sim = _build_engine(tmp_path, snaps)
    profile = CalibrationProfile(
        profile_id="p1", name="P1", description="", client_width=800, client_height=600
    )
    auth = AutomationAuthorization(
        mode=ExecutionMode.SIMULATION,
        authorized_profile_id="p1",
        equipment_policy=EquipmentPolicy.AUTO_EQUIP,
        equip_authorized=True,
        sell_authorized=False,
    )
    st, _reason, rec, eq, sold, wait = engine.evaluate_and_handle_equipment(profile, auth)
    assert st == WorkflowState.COMPLETED
    assert "Equipar" in rec
    assert len(sim.clicks) == 1
    assert eq == 1 and sold == 0 and wait == 0


def test_equipment_downgrade_blocked_without_sell_authorization(tmp_path: Path) -> None:
    snaps = [_comp_snap(ArrowClassification.DOWNGRADE)]
    engine, sim = _build_engine(tmp_path, snaps)
    profile = CalibrationProfile(
        profile_id="p1", name="P1", description="", client_width=800, client_height=600
    )
    auth = AutomationAuthorization(
        mode=ExecutionMode.SIMULATION,
        authorized_profile_id="p1",
        equipment_policy=EquipmentPolicy.AUTO_SELL,
        equip_authorized=False,
        sell_authorized=False,
    )
    st, _reason, _rec, eq, sold, wait = engine.evaluate_and_handle_equipment(profile, auth)
    assert st == WorkflowState.PAUSED
    assert eq == 0 and sold == 0 and wait == 1
    assert len(sim.clicks) == 0


def test_equipment_downgrade_sells_when_authorized(tmp_path: Path) -> None:
    snaps = [
        _comp_snap(ArrowClassification.DOWNGRADE),
        _comp_snap(ArrowClassification.DOWNGRADE),
        _idle_snap(),
    ]
    engine, sim = _build_engine(tmp_path, snaps)
    profile = CalibrationProfile(
        profile_id="p1", name="P1", description="", client_width=800, client_height=600
    )
    auth = AutomationAuthorization(
        mode=ExecutionMode.SIMULATION,
        authorized_profile_id="p1",
        equipment_policy=EquipmentPolicy.FULL_MANAGEMENT,
        equip_authorized=True,
        sell_authorized=True,
    )
    st, _reason, rec, eq, sold, wait = engine.evaluate_and_handle_equipment(profile, auth)
    assert st == WorkflowState.COMPLETED
    assert "Vender" in rec
    assert len(sim.clicks) == 1
    assert eq == 0 and sold == 1 and wait == 0


def test_equipment_ambiguous_pauses_without_clicking(tmp_path: Path) -> None:
    snaps = [_comp_snap(ArrowClassification.AMBIGUOUS)]
    engine, sim = _build_engine(tmp_path, snaps)
    profile = CalibrationProfile(
        profile_id="p1", name="P1", description="", client_width=800, client_height=600
    )
    auth = AutomationAuthorization(
        mode=ExecutionMode.SIMULATION,
        authorized_profile_id="p1",
        equipment_policy=EquipmentPolicy.FULL_MANAGEMENT,
        equip_authorized=True,
        sell_authorized=True,
    )
    st, _reason, _rec, eq, sold, wait = engine.evaluate_and_handle_equipment(profile, auth)
    assert st == WorkflowState.PAUSED
    assert eq == 0 and sold == 0 and wait == 1
    assert len(sim.clicks) == 0


def test_equipment_duplicate_click_prevented_if_dialog_stays_open(tmp_path: Path) -> None:
    snaps = [_comp_snap(ArrowClassification.UPGRADE), _comp_snap(ArrowClassification.UPGRADE)]
    engine, sim = _build_engine(tmp_path, snaps)
    profile = CalibrationProfile(
        profile_id="p1", name="P1", description="", client_width=800, client_height=600
    )
    auth = AutomationAuthorization(
        mode=ExecutionMode.SIMULATION,
        authorized_profile_id="p1",
        equipment_policy=EquipmentPolicy.AUTO_EQUIP,
        equip_authorized=True,
    )
    st, reason, _rec, eq, _sold, wait = engine.evaluate_and_handle_equipment(profile, auth)
    assert st == WorkflowState.PAUSED
    assert "não repetir" in reason.lower()
    assert eq == 0 and wait == 1
    assert len(sim.clicks) == 1


def test_open_equipment_when_equipment_found(tmp_path: Path) -> None:
    found_snap = GameStateSnapshot(
        state=GameScreenState.EQUIPMENT_FOUND,
        reason="Equipamento obtido",
        session_id="s1",
        frame_id="f1",
        frame_width=800,
        frame_height=600,
        element_results={
            "equipment.result_item": _det("equipment.result_item", BoundingBox(150, 150, 50, 50)),
        },
    )
    snaps = [found_snap, _comp_snap(ArrowClassification.UPGRADE)]
    engine, sim = _build_engine(tmp_path, snaps)
    profile = CalibrationProfile(
        profile_id="p1", name="P1", description="", client_width=800, client_height=600
    )
    auth = AutomationAuthorization(
        mode=ExecutionMode.SIMULATION,
        authorized_profile_id="p1",
        equipment_policy=EquipmentPolicy.RECOMMEND_ONLY,
    )
    st, _reason, rec, _eq, _sold, wait = engine.evaluate_and_handle_equipment(profile, auth)
    assert st == WorkflowState.PAUSED
    assert wait == 1
    assert "Equipar" in rec
    assert len(sim.clicks) == 1
    assert time.monotonic() > 0
