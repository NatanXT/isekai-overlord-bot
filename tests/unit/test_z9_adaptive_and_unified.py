"""Regression tests for R0.1.0-Z.9 adaptive visual recognition, focus wait, and preview."""

from __future__ import annotations

import hashlib
import queue
from datetime import datetime
from pathlib import Path
from unittest.mock import MagicMock

import cv2
import numpy as np

from isekai_bot.automation.action_executor import ActionExecutor
from isekai_bot.automation.click_validation import ClickValidator
from isekai_bot.automation.forge_workflow import ForgeWorkflowEngine
from isekai_bot.automation.input_adapter import InputAdapter, SimulatedInputBackend
from isekai_bot.automation.models import (
    ExecutionMode,
    WorkflowState,
)
from isekai_bot.core.config import ConfigManager
from isekai_bot.core.paths import ensure_directories, resolve_app_paths
from isekai_bot.core.state import AppState, StateManager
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
from isekai_bot.safety.execution_guard import ExecutionGuard
from isekai_bot.ui.components.detection_overlay import DetectionOverlay
from isekai_bot.ui.controllers.diagnostics_controller import DiagnosticsController
from isekai_bot.ui.theme.tokens import DARK_TOKENS
from isekai_bot.vision.calibration.models import (
    CalibrationProfile,
    ElementReference,
    RegionOfInterest,
)
from isekai_bot.vision.capture_storage import CaptureStorageManager
from isekai_bot.vision.image_models import CaptureResult, CaptureStatus
from isekai_bot.vision.recognition.game_state_detector import GameStateDetector
from isekai_bot.vision.recognition.models import (
    ArrowClassification,
    BoundingBox,
    GameScreenState,
    RecognitionStatus,
)
from isekai_bot.vision.recognition.recognition_service import RecognitionService
from isekai_bot.vision.recognition.template_cache import TemplateCache
from isekai_bot.vision.screen_capture import ScreenCaptureService


def _roi(eid: str, pid: str, x: int, y: int, w: int, h: int, fw: int, fh: int) -> RegionOfInterest:
    return RegionOfInterest(
        roi_id=f"roi_{eid}",
        element_id=eid,
        profile_id=pid,
        x=x,
        y=y,
        width=w,
        height=h,
        normalized_x=x / fw,
        normalized_y=y / fh,
        normalized_width=w / fw,
        normalized_height=h / fh,
        reference_width=fw,
        reference_height=fh,
        source_capture_id=None,
        created_at="2026-12-22T00:00:00",
        updated_at="2026-12-22T00:00:00",
    )


def _ref(
    rid: str,
    pid: str,
    eid: str,
    rel_path: str,
    sha: str,
    x: int,
    y: int,
    w: int,
    h: int,
    fw: int,
    fh: int,
) -> ElementReference:
    return ElementReference(
        reference_id=rid,
        profile_id=pid,
        element_id=eid,
        friendly_name=eid,
        template_id=f"tmpl_{rid}",
        roi_id=f"roi_{eid}",
        x=x,
        y=y,
        width=w,
        height=h,
        normalized_x=x / fw,
        normalized_y=y / fh,
        normalized_width=w / fw,
        normalized_height=h / fh,
        reference_width=fw,
        reference_height=fh,
        source_image_id="img_z9",
        source_kind="test",
        source_label="test",
        template_rel_path=rel_path,
        template_sha256=sha,
    )


def _save_png(templates_dir: Path, rel_path: str, patch_bgr: np.ndarray) -> str:
    out = templates_dir / rel_path
    out.parent.mkdir(parents=True, exist_ok=True)
    ok, buf = cv2.imencode(".png", patch_bgr)
    assert ok
    data = buf.tobytes()
    out.write_bytes(data)
    return hashlib.sha256(data).hexdigest()


def _textured_patch(w: int, h: int, seed: int, text: str = "") -> np.ndarray:
    rng = np.random.default_rng(seed)
    patch = rng.integers(35, 205, size=(h, w, 3), dtype=np.uint8)
    if text:
        cv2.putText(patch, text, (4, h - 6), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 2)
    return patch


def test_z9_01_adaptive_search_finds_shifted_and_scaled_element_and_blocks_ambiguous(
    tmp_path: Path,
) -> None:
    """Elements shifted beyond level-1 margin or slightly scaled are detected; ambiguous blocks."""
    templates_dir = tmp_path / "templates"
    fw, fh = 500, 400
    pid = "prof_z9_01"
    btn = _textured_patch(80, 32, seed=201, text="VEND")
    sha = _save_png(templates_dir, "sell.png", btn)

    profile = CalibrationProfile(
        profile_id=pid,
        name="Adaptive Shift",
        description="",
        client_width=fw,
        client_height=fh,
        elements={
            "equipment.sell_button": _roi("equipment.sell_button", pid, 50, 50, 80, 32, fw, fh)
        },
        references={
            "r_sell": _ref(
                "r_sell", pid, "equipment.sell_button", "sell.png", sha, 50, 50, 80, 32, fw, fh
            )
        },
    )
    svc = RecognitionService(templates_dir=templates_dir, cache=TemplateCache())

    # 1) Shifted +150px Y and +120px X (well beyond level-1 margin)
    frame_shifted = np.full((fh, fw, 3), 20, dtype=np.uint8)
    frame_shifted[200:232, 170:250] = btn
    res_shift = svc.recognize_element(
        frame_bgr=frame_shifted, profile=profile, element_id="equipment.sell_button"
    )
    assert res_shift.status == RecognitionStatus.DETECTED
    assert res_shift.detected_box == BoundingBox(x=170, y=200, width=80, height=32)
    assert res_shift.calibrated_box == BoundingBox(x=50, y=50, width=80, height=32)
    assert res_shift.search_level == "level2_expanded"

    # 2) Slightly scaled (1.05x)
    scaled = cv2.resize(btn, (84, 34), interpolation=cv2.INTER_CUBIC)
    frame_scaled = np.full((fh, fw, 3), 20, dtype=np.uint8)
    frame_scaled[50:84, 50:134] = scaled
    res_scale = svc.recognize_element(
        frame_bgr=frame_scaled, profile=profile, element_id="equipment.sell_button"
    )
    assert res_scale.status == RecognitionStatus.DETECTED
    assert res_scale.search_level == "level4_multiscale"

    # 3) Two identical candidates in the search region -> AMBIGUOUS (never clicks)
    frame_amb = np.full((fh, fw, 3), 20, dtype=np.uint8)
    frame_amb[50:82, 50:130] = btn
    frame_amb[50:82, 160:240] = btn
    res_amb = svc.recognize_element(
        frame_bgr=frame_amb,
        profile=profile,
        element_id="equipment.sell_button",
        search_region_override=BoundingBox(x=20, y=20, width=260, height=100),
    )
    assert res_amb.status == RecognitionStatus.AMBIGUOUS


def test_z9_02_rarity_selector_detected_regardless_of_displayed_rarity(tmp_path: Path) -> None:
    """Selector calibrated with Lendário is still detected when showing Mítico or Sagrado."""
    templates_dir = tmp_path / "templates"
    fw, fh = 400, 300
    pid = "prof_z9_02"

    def _make_selector(interior_color: tuple[int, int, int], label: str) -> np.ndarray:
        sel = np.full((36, 160, 3), (60, 60, 75), dtype=np.uint8)
        # Stable border & decorative frame + right dropdown arrow
        cv2.rectangle(sel, (0, 0), (159, 35), (210, 190, 120), 2)
        cv2.rectangle(sel, (130, 4), (155, 31), (95, 95, 115), -1)
        pts = np.array([[136, 12], [149, 12], [142, 24]], dtype=np.int32)
        cv2.fillPoly(sel, [pts], (240, 240, 240))
        # Variable interior (color + text)
        cv2.rectangle(sel, (14, 9), (116, 26), interior_color, -1)
        cv2.putText(sel, label, (18, 23), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (255, 255, 255), 1)
        return sel

    tmpl_legend = _make_selector((30, 130, 220), "LEND")
    sha = _save_png(templates_dir, "rsel.png", tmpl_legend)
    profile = CalibrationProfile(
        profile_id=pid,
        name="Selector Mask",
        description="",
        client_width=fw,
        client_height=fh,
        elements={
            "forge.rarity_selector": _roi("forge.rarity_selector", pid, 100, 80, 160, 36, fw, fh)
        },
        references={
            "r_sel": _ref(
                "r_sel", pid, "forge.rarity_selector", "rsel.png", sha, 100, 80, 160, 36, fw, fh
            )
        },
    )
    svc = RecognitionService(templates_dir=templates_dir, cache=TemplateCache())

    for color, txt in (((180, 40, 160), "MITI"), ((40, 40, 210), "SAGR")):
        frame = np.full((fh, fw, 3), 15, dtype=np.uint8)
        frame[80:116, 100:260] = _make_selector(color, txt)
        res = svc.recognize_element(
            frame_bgr=frame, profile=profile, element_id="forge.rarity_selector"
        )
        assert res.status == RecognitionStatus.DETECTED


def test_z9_03_comparison_buttons_detected_when_panel_grows_vertically(tmp_path: Path) -> None:
    """Sell and Equip buttons shifted down +140px by extra item attributes are detected."""
    templates_dir = tmp_path / "templates"
    fw, fh = 600, 520
    pid = "prof_z9_03"

    dlg_hdr = _textured_patch(260, 44, seed=301, text="NOVO EQUIP")
    sell_btn = np.full((34, 96, 3), (40, 190, 230), dtype=np.uint8)  # Yellow button
    cv2.putText(sell_btn, "Vender", (12, 23), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (20, 20, 20), 2)
    equip_btn = np.full((34, 96, 3), (50, 185, 65), dtype=np.uint8)  # Green button
    cv2.putText(equip_btn, "Equipar", (10, 23), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (255, 255, 255), 2)

    sha_dlg = _save_png(templates_dir, "cdlg.png", dlg_hdr)
    sha_sell = _save_png(templates_dir, "sell.png", sell_btn)
    sha_eq = _save_png(templates_dir, "equip.png", equip_btn)

    profile = CalibrationProfile(
        profile_id=pid,
        name="Variable Height Comparison",
        description="",
        client_width=fw,
        client_height=fh,
        elements={
            "equipment.comparison_dialog": _roi(
                "equipment.comparison_dialog", pid, 180, 40, 260, 44, fw, fh
            ),
            "equipment.comparison_indicator_region": _roi(
                "equipment.comparison_indicator_region", pid, 190, 96, 40, 32, fw, fh
            ),
            "equipment.sell_button": _roi("equipment.sell_button", pid, 190, 220, 96, 34, fw, fh),
            "equipment.equip_button": _roi("equipment.equip_button", pid, 310, 220, 96, 34, fw, fh),
        },
        references={
            "r_dlg": _ref(
                "r_dlg",
                pid,
                "equipment.comparison_dialog",
                "cdlg.png",
                sha_dlg,
                180,
                40,
                260,
                44,
                fw,
                fh,
            ),
            "r_sell": _ref(
                "r_sell",
                pid,
                "equipment.sell_button",
                "sell.png",
                sha_sell,
                190,
                220,
                96,
                34,
                fw,
                fh,
            ),
            "r_eq": _ref(
                "r_eq",
                pid,
                "equipment.equip_button",
                "equip.png",
                sha_eq,
                310,
                220,
                96,
                34,
                fw,
                fh,
            ),
        },
    )
    detector = GameStateDetector(
        RecognitionService(templates_dir=templates_dir, cache=TemplateCache())
    )

    # Tall equipment panel: buttons shifted down +140px (y=360 instead of y=220), no arrow
    frame = np.full((fh, fw, 3), 25, dtype=np.uint8)
    frame[40:84, 180:440] = dlg_hdr
    frame[360:394, 190:286] = sell_btn
    frame[360:394, 310:406] = equip_btn

    snap = detector.detect_state(frame_bgr=frame, profile=profile)
    assert snap.state == GameScreenState.EQUIPMENT_COMPARISON
    assert snap.element_results["equipment.sell_button"].status == RecognitionStatus.DETECTED
    assert snap.element_results["equipment.sell_button"].detected_box.y == 360
    assert snap.element_results["equipment.equip_button"].status == RecognitionStatus.DETECTED
    assert snap.element_results["equipment.equip_button"].detected_box.y == 360
    # Green Equip button must NOT be confused with UPGRADE arrow when indicator region is empty
    assert snap.indicator_result is not None
    assert snap.indicator_result.classification != ArrowClassification.UPGRADE


def test_z9_04_waiting_for_game_focus_succeeds_times_out_and_cancels_on_f8(tmp_path: Path) -> None:
    """Focus wait emits WAITING_FOR_GAME_FOCUS, succeeds on return, times out, and cancels on F8."""
    detector = MagicMock(spec=GameStateDetector)
    estop = EmergencyStopController()
    executor = ActionExecutor(
        ClickValidator(AutomationGuard(estop)), InputAdapter(SimulatedInputBackend())
    )
    win_bg = WindowInfo(
        identity=WindowIdentity(1001, 2002, "IsekaiWaifuOverlord.exe", None, "Unity", 111, "s1"),
        title="IsekaiWaifuOverlord",
        geometry=WindowGeometry(0, 0, 400, 300, 0, 0, 400, 300),
        state=WindowState(True, False, True, False),
        monitor=MonitorInfo("D1", 0, 0, 1920, 1080, 1920, 1080, True, 96, 100),
        updated_at=datetime.now(),
    )
    win_fg = WindowInfo(
        identity=win_bg.identity,
        title=win_bg.title,
        geometry=win_bg.geometry,
        state=WindowState(True, False, True, True),
        monitor=win_bg.monitor,
        updated_at=datetime.now(),
    )

    # 1) User returns after 2 polls
    calls = {"n": 0}

    def _refresh_then_fg(_ident):
        calls["n"] += 1
        return win_fg if calls["n"] >= 3 else win_bg

    wm = MagicMock(spec=WindowManager)
    wm.refresh_window.side_effect = _refresh_then_fg
    engine = ForgeWorkflowEngine(
        detector=detector,
        executor=executor,
        window_manager=wm,
        emergency_stop=estop,
        capture_with_reason_fn=lambda: (None, "stop", "s1"),
        get_window_fn=lambda: win_bg,
        stabilization_delay_s=0.01,
        focus_wait_timeout_s=2.0,
    )
    auth = AutomationAuthorization(
        mode=ExecutionMode.SINGLE_FORGE_RUN,
        real_execution_authorized=True,
        terms_confirmed=True,
        authorized_hwnd=1001,
        authorized_pid=2002,
    )
    emitted: list[WorkflowState] = []
    ok, st, _ = engine._wait_for_game_focus(auth, lambda s, _r: emitted.append(s))
    assert ok is True
    assert st == WorkflowState.READY
    assert WorkflowState.WAITING_FOR_GAME_FOCUS in emitted

    # 2) Timeout
    wm_bg = MagicMock(spec=WindowManager)
    wm_bg.refresh_window.return_value = win_bg
    engine_to = ForgeWorkflowEngine(
        detector=detector,
        executor=executor,
        window_manager=wm_bg,
        emergency_stop=estop,
        capture_with_reason_fn=lambda: (None, "stop", "s1"),
        get_window_fn=lambda: win_bg,
        focus_wait_timeout_s=0.05,
    )
    ok_to, st_to, _ = engine_to._wait_for_game_focus(auth, lambda *_a: None)
    assert ok_to is False
    assert st_to == WorkflowState.TIMEOUT

    # 3) F8 cancels wait
    estop.trigger("F8 teste")
    ok_f8, st_f8, _ = engine_to._wait_for_game_focus(auth, lambda *_a: None)
    assert ok_f8 is False
    assert st_f8 == WorkflowState.STOPPED


def test_z9_06_preview_controller_method_and_overlay_render_frame(tmp_path: Path, ctk_root) -> None:
    """DiagnosticsController.capture_preview_result and DetectionOverlay.render_frame work cleanly."""
    bdir = tmp_path / "boot"
    bdir.mkdir()
    cm = ConfigManager(bdir / "settings.json")
    cfg = cm.load()
    paths = resolve_app_paths(bdir, None)
    ensure_directories(paths)

    ident = WindowIdentity(1001, 2002, "IsekaiWaifuOverlord.exe", None, "Unity", 111, "s1")
    win = WindowInfo(
        identity=ident,
        title="IsekaiWaifuOverlord",
        geometry=WindowGeometry(0, 0, 320, 240, 0, 0, 320, 240),
        state=WindowState(True, False, True, True),
        monitor=MonitorInfo("D1", 0, 0, 1920, 1080, 1920, 1080, True, 96, 100),
        updated_at=datetime.now(),
    )
    frame = np.full((240, 320, 3), 50, dtype=np.uint8)
    cap_res = CaptureResult(
        status=CaptureStatus.SUCCESS,
        timestamp=datetime.now(),
        width=320,
        height=240,
        geometry=win.geometry,
        window_identity=ident,
        duration_ms=5.0,
        image_bgr=frame,
        capture_backend="PrintWindow",
    )
    cap_svc = MagicMock(spec=ScreenCaptureService)
    cap_svc.capture_window.return_value = cap_res
    sm = StateManager()
    sm.transition_to(AppState.CONNECTED, "Conectado")

    ctrl = DiagnosticsController(
        paths=paths,
        config=cfg,
        config_manager=cm,
        state_manager=sm,
        window_manager=MagicMock(spec=WindowManager),
        capture_service=cap_svc,
        storage_manager=CaptureStorageManager(paths=paths, settings=cfg.storage),
        execution_guard=ExecutionGuard(),
        ui_queue=queue.Queue(),
    )
    ctrl._connected_identity = ident
    ctrl._connected_window = win
    ctrl._session_id = "s1"

    got_cap, err = ctrl.capture_preview_result()
    assert err == ""
    assert got_cap is cap_res
    assert ctrl.connected_identity == ident

    overlay = DetectionOverlay(ctk_root, DARK_TOKENS)
    try:
        overlay.render_frame(frame, snapshot=None, show_boxes=True, show_labels=True)
        assert overlay._annotated_pil is not None
    finally:
        overlay.destroy()
        ctrl.shutdown()
