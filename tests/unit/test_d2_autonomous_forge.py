"""Regression tests for R0.1.0-D.2 autonomous forge, hammer dropdown, F8, and NO_RESOURCES priority."""

from __future__ import annotations

import queue
from datetime import datetime
from pathlib import Path

import numpy as np

from isekai_bot.automation.action_executor import ActionExecutor
from isekai_bot.automation.click_validation import ClickValidator
from isekai_bot.automation.forge_workflow import ForgeWorkflowEngine, assess_forge_readiness
from isekai_bot.automation.input_adapter import InputAdapter, SimulatedInputBackend
from isekai_bot.automation.models import ExecutionMode, HammerStrategy, StepStatus, WorkflowState
from isekai_bot.core.paths import AppPaths, ensure_directories, resolve_app_paths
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
from isekai_bot.ui.controllers.automation_controller import (
    AutomationController,
    AutomationUiCallbacks,
)
from isekai_bot.vision.calibration.calibration_service import (
    CalibrationService,
    compute_image_source_id,
)
from isekai_bot.vision.calibration.catalog import ElementCatalog, get_element_scope_pt
from isekai_bot.vision.recognition.color_analyzer import ColorAnalyzer
from isekai_bot.vision.recognition.game_state_detector import GameStateDetector
from isekai_bot.vision.recognition.hammer_analyzer import HammerDropdownAnalyzer
from isekai_bot.vision.recognition.models import (
    BoundingBox,
    ElementRecognitionResult,
    GameScreenState,
    GameStateSnapshot,
    HammerOptionCandidate,
    HammerRecognitionResult,
    RarityRecognitionResult,
    RaritySelectorState,
    RecognitionStatus,
)
from isekai_bot.vision.recognition.recognition_service import RecognitionService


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


def test_catalog_pt_br_scopes_and_hammer_elements() -> None:
    cat = ElementCatalog()
    assert cat.get("forge.hammer_selector") is not None
    assert cat.get("forge.hammer_options_region") is not None
    assert get_element_scope_pt("forge.auto_button") == "Obrigatório da forja"
    assert get_element_scope_pt("equipment.sell_button") == "Equipamentos (etapa futura)"
    assert get_element_scope_pt("state.unknown") == "Automático (sem calibração)"


def test_no_resources_does_not_override_equipment_comparison_or_found(tmp_path: Path) -> None:
    paths = _make_paths(tmp_path)
    cal = CalibrationService(paths)
    profile = cal.create_profile("PriorityTest", "", None)
    profile.client_width = 320
    profile.client_height = 240

    scene = np.full((240, 320, 3), 25, dtype=np.uint8)
    rng = np.random.default_rng(12)
    scene[20:50, 20:80] = rng.integers(50, 230, size=(30, 60, 3), dtype=np.uint8)
    scene[160:190, 40:100] = rng.integers(50, 230, size=(30, 60, 3), dtype=np.uint8)
    scene[160:190, 180:240] = rng.integers(50, 230, size=(30, 60, 3), dtype=np.uint8)

    src_id = compute_image_source_id(scene)
    cal.save_new_reference(profile, "state.no_resources", scene, 20, 20, 60, 30, src_id)
    cal.save_new_reference(profile, "equipment.equip_button", scene, 40, 160, 60, 30, src_id)
    cal.save_new_reference(profile, "equipment.sell_button", scene, 180, 160, 60, 30, src_id)

    detector = GameStateDetector(RecognitionService(paths.calibration_templates_dir, cal.catalog))
    snap = detector.detect_state(scene, profile, session_id="s1", frame_id="f1")
    assert snap.state == GameScreenState.EQUIPMENT_COMPARISON


def test_hammer_dropdown_analyzer_distinguishes_unlocked_vs_blocked_options() -> None:
    analyzer = HammerDropdownAnalyzer()
    unlocked = np.full((24, 60, 3), (180, 180, 180), dtype=np.uint8)  # bright
    dark_locked = np.full((24, 60, 3), (40, 40, 40), dtype=np.uint8)  # darkened
    red_locked = np.full((24, 60, 3), (20, 20, 200), dtype=np.uint8)  # red-locked

    assert analyzer.classify_slot_availability(unlocked)[0] is True
    assert analyzer.classify_slot_availability(dark_locked)[0] is False
    assert analyzer.classify_slot_availability(red_locked)[0] is False


def test_autonomous_single_forge_with_dropdown_and_f8_prerequisite(tmp_path: Path) -> None:
    paths = _make_paths(tmp_path)
    ui_q: queue.Queue = queue.Queue()
    rec = RecognitionService(paths.calibration_templates_dir)
    ctrl = AutomationController(
        recognition_service=rec,
        state_detector=GameStateDetector(rec, ColorAnalyzer()),
        window_manager=WindowManager(),
        capture_with_reason_fn=lambda: (None, "x", ""),
        get_window_fn=lambda: None,
        ui_queue=ui_q,
        enable_global_hotkey=False,
    )
    em_events: list[str] = []
    ctrl.bind_callbacks(
        AutomationUiCallbacks(
            on_progress=lambda _p: None,
            on_readiness_updated=lambda _r: None,
            on_running_changed=lambda _b: None,
            on_message=lambda _m, _l: None,
            on_emergency_changed=lambda r: em_events.append(r),
        )
    )
    try:
        # F8 trigger -> UI notification + blocks start_workflow until manual reset
        ctrl.emergency_stop.trigger("F8 teste")
        while not ui_q.empty():
            ui_q.get_nowait()()
        assert len(em_events) == 1
        assert ctrl.is_running is False
    finally:
        ctrl.shutdown()

    # Full autonomous single forge using HammerDropdown (20 available, 30 & 60 blocked)
    win = _win()
    wm = _StubWM(win)
    estop = EmergencyStopController()
    guard = AutomationGuard(estop)
    sim = SimulatedInputBackend()
    real_mock = SimulatedInputBackend()
    real_mock.is_simulation = False
    executor = ActionExecutor(ClickValidator(guard), InputAdapter(sim, real_mock))

    from isekai_bot.vision.calibration.models import CalibrationProfile

    prof = CalibrationProfile(
        profile_id="p1",
        name="P1",
        description="",
        game_process_name="IsekaiWaifuOverlord.exe",
        game_window_title="IsekaiWaifuOverlord",
        client_width=800,
        client_height=600,
        aspect_ratio="4:3",
        dpi=96,
        display_scale=100,
        language="pt-BR",
        created_at="2026-12-19T00:00:00",
        updated_at="2026-12-19T00:00:00",
    )
    dummy_frame = np.zeros((600, 800, 3), dtype=np.uint8)

    opt_20 = HammerOptionCandidate("20 martelos", 20, BoundingBox(100, 100, 40, 20), True, "ok")
    opt_30 = HammerOptionCandidate(
        "30 martelos", 30, BoundingBox(100, 130, 40, 20), False, "blocked"
    )
    opt_60 = HammerOptionCandidate(
        "60 martelos", 60, BoundingBox(100, 160, 40, 20), False, "blocked"
    )

    s_idle = GameStateSnapshot(
        GameScreenState.FORGE_IDLE,
        "idle",
        "s1",
        "f1",
        800,
        600,
        compatibility_status="COMPATIBLE",
        element_results={"forge.auto_button": _det("forge.auto_button")},
    )
    s_menu_rarity_closed = GameStateSnapshot(
        GameScreenState.AUTO_FORGE_MENU,
        "menu",
        "s1",
        "f1",
        800,
        600,
        compatibility_status="COMPATIBLE",
        element_results={"forge.rarity_selector": _det("forge.rarity_selector")},
        rarity_result=RarityRecognitionResult(
            RaritySelectorState.SELECTOR_CLOSED,
            "rarity.mythic",
            "Mítico",
            selector_box=BoundingBox(50, 50, 40, 20),
        ),
    )
    s_menu_rarity_open = GameStateSnapshot(
        GameScreenState.AUTO_FORGE_MENU,
        "menu",
        "s1",
        "f1",
        800,
        600,
        compatibility_status="COMPATIBLE",
        element_results={"rarity.mythic": _det("rarity.mythic")},
        rarity_result=RarityRecognitionResult(
            RaritySelectorState.DESIRED_AVAILABLE,
            "rarity.mythic",
            "Mítico",
            option_box=BoundingBox(50, 50, 40, 20),
        ),
    )
    s_menu_hammer_closed = GameStateSnapshot(
        GameScreenState.AUTO_FORGE_MENU,
        "menu",
        "s1",
        "f1",
        800,
        600,
        compatibility_status="COMPATIBLE",
        element_results={
            "forge.hammer_selector": _det("forge.hammer_selector"),
            "forge.start_button": _det("forge.start_button"),
        },
        rarity_result=RarityRecognitionResult(
            RaritySelectorState.DESIRED_SELECTED, "rarity.mythic", "Mítico"
        ),
        hammer_result=HammerRecognitionResult(
            None, False, False, None, "closed", selector_box=BoundingBox(50, 50, 40, 20)
        ),
    )
    s_menu_hammer_open = GameStateSnapshot(
        GameScreenState.AUTO_FORGE_MENU,
        "menu",
        "s1",
        "f1",
        800,
        600,
        compatibility_status="COMPATIBLE",
        element_results={"forge.hammer_options_region": _det("forge.hammer_options_region")},
        hammer_result=HammerRecognitionResult(
            None,
            False,
            False,
            20,
            "open",
            selector_box=BoundingBox(50, 50, 40, 20),
            options_region_box=BoundingBox(90, 90, 60, 100),
            is_dropdown_open=True,
            options=(opt_20, opt_30, opt_60),
            best_available_option=opt_20,
            has_blocked_options=True,
        ),
    )
    s_menu_hammer_confirmed = GameStateSnapshot(
        GameScreenState.AUTO_FORGE_MENU,
        "menu",
        "s1",
        "f1",
        800,
        600,
        compatibility_status="COMPATIBLE",
        element_results={
            "forge.hammer_selector": _det("forge.hammer_selector"),
            "forge.start_button": _det("forge.start_button"),
        },
        rarity_result=RarityRecognitionResult(
            RaritySelectorState.DESIRED_SELECTED, "rarity.mythic", "Mítico"
        ),
        hammer_result=HammerRecognitionResult(
            None, False, False, 20, "confirmed", selector_box=BoundingBox(50, 50, 40, 20)
        ),
    )
    s_started = GameStateSnapshot(
        GameScreenState.EQUIPMENT_FOUND,
        "equip",
        "s1",
        "f1",
        800,
        600,
        compatibility_status="COMPATIBLE",
    )

    class _Seq:
        def __init__(self, seq: list[GameStateSnapshot]) -> None:
            self.seq = seq
            self.i = 0

        def detect_state(self, **_kw) -> GameStateSnapshot:
            it = self.seq[min(self.i, len(self.seq) - 1)]
            self.i += 1
            return it

    wf = ForgeWorkflowEngine(
        detector=_Seq(
            [
                s_idle,
                s_menu_rarity_closed,
                s_menu_rarity_open,
                s_menu_hammer_closed,
                s_menu_hammer_open,
                s_menu_hammer_confirmed,
                s_menu_hammer_confirmed,
                s_started,
            ]
        ),  # type: ignore[arg-type]
        executor=executor,
        window_manager=wm,  # type: ignore[arg-type]
        emergency_stop=estop,
        capture_with_reason_fn=lambda: (dummy_frame, None, "s1"),
        get_window_fn=lambda: win,
        stabilization_delay_s=0.02,
    )
    prog = wf.run(
        prof,
        AutomationAuthorization(
            mode=ExecutionMode.SINGLE_FORGE_RUN,
            real_execution_authorized=True,
            terms_confirmed=True,
            hammer_consumption_authorized=True,
            authorized_profile_id="p1",
            authorized_rarity_id="rarity.mythic",
            authorized_session_id="s1",
            require_hotkey=False,  # Simulated backend test
        ),
        desired_rarity_id="rarity.mythic",
        hammer_strategy=HammerStrategy.MAX_AVAILABLE,
    )
    assert prog.state == WorkflowState.COMPLETED
    assert prog.steps["confirm_hammers"] == StepStatus.CONFIRMED
    assert "20 martelos" in prog.selected_hammers
    # 6 clicks: OPEN_AUTO, OPEN_RARITY, SELECT_RARITY, OPEN_HAMMER, SELECT_HAMMER(20), START_FORGE
    assert len(real_mock.clicks) == 6
    # Verify blocked 30/60 (y=140, 170) were NEVER clicked; 20 (y=110) was clicked
    assert any(c.screen_y == 110 for c in real_mock.clicks)
    assert not any(c.screen_y in (140, 170) for c in real_mock.clicks)

    # Check readiness helper exists and accepts profile
    assert assess_forge_readiness(prof, rec).test_open_auto_ready is False
