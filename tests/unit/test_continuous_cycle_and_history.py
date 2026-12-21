"""Unit tests for continuous cycle (R0.1.0-L), session history (R0.1.0-O), and packaging spec (R0.1.0-H)."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import numpy as np

from isekai_bot.automation.action_executor import ActionExecutor
from isekai_bot.automation.click_validation import ClickValidator
from isekai_bot.automation.forge_workflow import ForgeWorkflowEngine
from isekai_bot.automation.input_adapter import InputAdapter, SimulatedInputBackend
from isekai_bot.automation.models import (
    EquipmentPolicy,
    ExecutionMode,
    ForgeWorkflowProgress,
    WorkflowState,
)
from isekai_bot.automation.session_history import SessionHistoryStore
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


def _det(eid: str, box: BoundingBox) -> ElementRecognitionResult:
    return ElementRecognitionResult(
        element_id=eid,
        friendly_name=eid,
        status=RecognitionStatus.DETECTED,
        detected_box=box,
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


def test_continuous_cycle_prioritizes_equipment_and_stops_on_no_resources() -> None:
    win = _win()
    wm = _StubWM(win)
    estop = EmergencyStopController()
    sim = SimulatedInputBackend()
    executor = ActionExecutor(
        validator=ClickValidator(AutomationGuard(estop)),
        input_adapter=InputAdapter(sim),
    )
    comp_snap = GameStateSnapshot(
        state=GameScreenState.EQUIPMENT_COMPARISON,
        reason="Comparação",
        session_id="s1",
        frame_id="f1",
        frame_width=800,
        frame_height=600,
        element_results={
            "equipment.equip_button": _det("equipment.equip_button", BoundingBox(100, 300, 80, 30)),
        },
        indicator_result=IndicatorAnalysisResult(
            classification=ArrowClassification.UPGRADE,
            green_ratio=0.4,
            red_ratio=0.0,
            up_score=0.9,
            down_score=0.0,
            reason="Seta verde",
        ),
    )
    idle_snap = GameStateSnapshot(
        state=GameScreenState.FORGE_IDLE,
        reason="Ocioso",
        session_id="s1",
        frame_id="f2",
        frame_width=800,
        frame_height=600,
    )
    no_res_snap = GameStateSnapshot(
        state=GameScreenState.NO_RESOURCES,
        reason="Sem martelos",
        session_id="s1",
        frame_id="f3",
        frame_width=800,
        frame_height=600,
    )
    engine = ForgeWorkflowEngine(
        detector=_SeqDetector([comp_snap, comp_snap, comp_snap, idle_snap, no_res_snap]),  # type: ignore[arg-type]
        executor=executor,
        window_manager=wm,  # type: ignore[arg-type]
        emergency_stop=estop,
        capture_with_reason_fn=lambda: (np.zeros((600, 800, 3), dtype=np.uint8), "f1", ""),
        get_window_fn=lambda: win,
        stabilization_delay_s=0.0,
    )
    profile = CalibrationProfile(
        profile_id="p1", name="P1", description="", client_width=800, client_height=600
    )
    auth = AutomationAuthorization(
        mode=ExecutionMode.CONTINUOUS_CYCLE,
        real_execution_authorized=True,
        terms_confirmed=True,
        require_hotkey=False,
        authorized_profile_id="p1",
        authorized_session_id="s1",
        authorized_hwnd=1001,
        authorized_pid=2002,
        equipment_policy=EquipmentPolicy.AUTO_EQUIP,
        equip_authorized=True,
        max_cycles=5,
    )
    prog = engine.run_continuous(profile, auth)
    assert prog.state == WorkflowState.COMPLETED
    assert prog.equipments_equipped == 1
    assert "sem martelos" in prog.reason.lower()


def test_session_history_store_persists_and_bounds_records(tmp_path: Path) -> None:
    store = SessionHistoryStore(tmp_path, max_records=10)
    for i in range(12):
        prog = ForgeWorkflowProgress(
            run_id=f"run_{i}",
            mode=ExecutionMode.SIMULATION,
            state=WorkflowState.COMPLETED,
            elapsed_s=1.2,
            reason=f"ok {i}",
            cycles_completed=i,
        )
        store.append_progress(
            prog, started_at="2026-12-19T12:00:00", profile_id="p1", rarity_id=None
        )

    loaded = store.load_all()
    assert len(loaded) == 10
    assert loaded[0].run_id == "run_11"
    assert loaded[-1].run_id == "run_2"


def test_packaging_spec_and_build_script_exist() -> None:
    root = Path(__file__).resolve().parents[2]
    spec = root / "packaging" / "isekai_bot.spec"
    script = root / "scripts" / "build-exe.ps1"
    assert spec.is_file()
    assert script.is_file()
    assert "isekai_bot" in spec.read_text(encoding="utf-8")
    assert "PyInstaller" in script.read_text(encoding="utf-8")
