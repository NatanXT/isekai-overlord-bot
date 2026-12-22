"""Regression tests for R0.1.0-Z.8 operational fixes (Z8-01 through Z8-05)."""

from __future__ import annotations

import hashlib
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import cv2
import numpy as np

from isekai_bot.automation.action_executor import ActionExecutor
from isekai_bot.automation.click_validation import ClickValidator
from isekai_bot.automation.forge_workflow import ForgeWorkflowEngine
from isekai_bot.automation.input_adapter import InputAdapter, SimulatedInputBackend
from isekai_bot.automation.models import (
    ExecutionMode,
    HammerStrategy,
    WorkflowState,
)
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
from isekai_bot.vision.calibration.catalog import ElementCatalog
from isekai_bot.vision.calibration.models import (
    CalibrationProfile,
    ElementReference,
    RegionOfInterest,
)
from isekai_bot.vision.recognition.game_state_detector import GameStateDetector
from isekai_bot.vision.recognition.hammer_analyzer import HammerDropdownAnalyzer
from isekai_bot.vision.recognition.models import (
    OptionAvailability,
    RaritySelectorState,
)
from isekai_bot.vision.recognition.recognition_service import RecognitionService
from isekai_bot.vision.recognition.template_cache import TemplateCache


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
        source_image_id="img_test",
        source_kind="test",
        source_label="test",
        template_rel_path=rel_path,
        template_sha256=sha,
    )


def _save_template(templates_dir: Path, rel_path: str, patch_bgr: np.ndarray) -> str:
    out = templates_dir / rel_path
    out.parent.mkdir(parents=True, exist_ok=True)
    ok, buf = cv2.imencode(".png", patch_bgr)
    assert ok
    data = buf.tobytes()
    out.write_bytes(data)
    return hashlib.sha256(data).hexdigest()


def _make_textured_patch(w: int, h: int, seed: int, text: str = "") -> np.ndarray:
    rng = np.random.default_rng(seed)
    patch = rng.integers(30, 210, size=(h, w, 3), dtype=np.uint8)
    if text:
        cv2.putText(patch, text, (4, h - 6), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (255, 255, 255), 2)
    return patch


def test_z8_01_guided_calibration_test_recognition_callback_real(tmp_path: Path, ctk_root) -> None:
    """Execute the real GuidedCalibrationView._on_test_recognition callback with real profile/image."""
    from isekai_bot.ui.components.guided_calibration_view import GuidedCalibrationView
    from isekai_bot.ui.theme.tokens import DARK_TOKENS

    templates_dir = tmp_path / "templates"
    frame = np.full((300, 400, 3), 25, dtype=np.uint8)
    patch = _make_textured_patch(80, 32, seed=101, text="AUTO")
    frame[40:72, 50:130] = patch
    sha = _save_template(templates_dir, "auto_btn.png", patch)

    profile = CalibrationProfile(
        profile_id="prof_z8_01",
        name="Teste Z8-01",
        description="",
        client_width=400,
        client_height=300,
        elements={
            "forge.auto_button": _roi("forge.auto_button", "prof_z8_01", 50, 40, 80, 32, 400, 300)
        },
        references={
            "ref_auto": _ref(
                "ref_auto",
                "prof_z8_01",
                "forge.auto_button",
                "auto_btn.png",
                sha,
                50,
                40,
                80,
                32,
                400,
                300,
            )
        },
    )

    rec_svc = RecognitionService(templates_dir=templates_dir, cache=TemplateCache())
    fake_ctrl = SimpleNamespace(
        active_profile=profile,
        active_image_bgr=frame,
        service=SimpleNamespace(catalog=ElementCatalog()),
        current_roi=None,
    )
    fake_journey = MagicMock()
    toasts: list[tuple[str, str]] = []

    view = GuidedCalibrationView(
        ctk_root,
        tokens=DARK_TOKENS,
        controller=fake_ctrl,
        journey_manager=fake_journey,
        notify_toast=lambda msg, lvl: toasts.append((msg, lvl)),
        recognition_service=rec_svc,
    )
    try:
        view._active_element_id = "forge.auto_button"
        view._on_test_recognition()
        fake_journey.mark_recognized.assert_called_once_with(
            "prof_z8_01", "forge.auto_button", True
        )
        assert "reconhecida" in view._validation_label.cget("text").lower()

        frame2 = frame.copy()
        frame2[0:10, 0:10] = 99
        fake_ctrl.active_image_bgr = frame2
        view._active_element_id = "forge.auto_button"
        view._on_test_recognition()
        assert fake_journey.mark_recognized.call_count == 2
    finally:
        view.destroy()


def test_z8_03_contextual_rarity_closed_selector_small_badge(tmp_path: Path) -> None:
    """Rarity calibrated in open dropdown is confirmed in closed selector across transitions."""
    templates_dir = tmp_path / "templates"
    frame_w, frame_h = 500, 400
    pid = "prof_z8_03b"

    sel_patch = _make_textured_patch(200, 44, seed=41)
    legend_patch = _make_textured_patch(50, 18, seed=42, text="L")
    mythic_patch = _make_textured_patch(50, 18, seed=43, text="M")
    sacred_patch = _make_textured_patch(50, 18, seed=44, text="S")
    auto_dlg_patch = _make_textured_patch(120, 40, seed=45, text="DLG")

    sha_sel = _save_template(templates_dir, "sel.png", sel_patch)
    sha_leg = _save_template(templates_dir, "leg.png", legend_patch)
    sha_myt = _save_template(templates_dir, "myt.png", mythic_patch)
    sha_sac = _save_template(templates_dir, "sac.png", sacred_patch)
    sha_dlg = _save_template(templates_dir, "dlg.png", auto_dlg_patch)

    profile = CalibrationProfile(
        profile_id=pid,
        name="Contextual Rarity Small Badge",
        description="",
        client_width=frame_w,
        client_height=frame_h,
        elements={
            "forge.auto_dialog": _roi("forge.auto_dialog", pid, 20, 20, 120, 40, frame_w, frame_h),
            "forge.rarity_selector": _roi(
                "forge.rarity_selector", pid, 150, 80, 200, 44, frame_w, frame_h
            ),
            "rarity.legendary": _roi("rarity.legendary", pid, 170, 190, 50, 18, frame_w, frame_h),
            "rarity.mythic": _roi("rarity.mythic", pid, 170, 220, 50, 18, frame_w, frame_h),
            "rarity.sacred": _roi("rarity.sacred", pid, 170, 250, 50, 18, frame_w, frame_h),
        },
        references={
            "r_dlg": _ref(
                "r_dlg",
                pid,
                "forge.auto_dialog",
                "dlg.png",
                sha_dlg,
                20,
                20,
                120,
                40,
                frame_w,
                frame_h,
            ),
            "r_sel": _ref(
                "r_sel",
                pid,
                "forge.rarity_selector",
                "sel.png",
                sha_sel,
                150,
                80,
                200,
                44,
                frame_w,
                frame_h,
            ),
            "r_leg": _ref(
                "r_leg",
                pid,
                "rarity.legendary",
                "leg.png",
                sha_leg,
                170,
                190,
                50,
                18,
                frame_w,
                frame_h,
            ),
            "r_myt": _ref(
                "r_myt",
                pid,
                "rarity.mythic",
                "myt.png",
                sha_myt,
                170,
                220,
                50,
                18,
                frame_w,
                frame_h,
            ),
            "r_sac": _ref(
                "r_sac",
                pid,
                "rarity.sacred",
                "sac.png",
                sha_sac,
                170,
                250,
                50,
                18,
                frame_w,
                frame_h,
            ),
        },
    )
    detector = GameStateDetector(
        RecognitionService(templates_dir=templates_dir, cache=TemplateCache())
    )

    for rarity_id, patch in (
        ("rarity.legendary", legend_patch),
        ("rarity.mythic", mythic_patch),
        ("rarity.sacred", sacred_patch),
        ("rarity.legendary", legend_patch),
    ):
        frame = np.full((frame_h, frame_w, 3), 20, dtype=np.uint8)
        frame[20:60, 20:140] = auto_dlg_patch
        frame[80:124, 150:350] = sel_patch
        frame[92:110, 170:220] = patch  # Shifted into closed selector_box
        snap = detector.detect_state(
            frame_bgr=frame,
            profile=profile,
            selected_rarity_element_id=rarity_id,
        )
        assert snap.rarity_result is not None
        assert snap.rarity_result.state == RaritySelectorState.DESIRED_SELECTED


def test_z8_04_hammer_rejects_partial_digits_and_separates_confidences() -> None:
    """Partial digit failure must not turn '100' into '10'; confidences stay separate."""
    analyzer = HammerDropdownAnalyzer()

    crop = np.zeros((44, 120, 3), dtype=np.uint8)
    cv2.putText(crop, "100", (10, 34), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (240, 240, 240), 2)
    qty_full, conf_full = analyzer.extract_quantity(crop, min_score=0.55)
    assert qty_full == 100
    assert conf_full >= 0.55

    corrupted = crop.copy()
    corrupted[12:34, 62:85] = 255
    qty_part, conf_part = analyzer.extract_quantity(corrupted, min_score=0.75)
    assert qty_part is None
    assert conf_part == 0.0

    red_slot = np.full((32, 100, 3), (30, 30, 220), dtype=np.uint8)
    avail, a_conf, _ = analyzer.classify_slot_availability_detailed(red_slot)
    assert avail == OptionAvailability.BLOCKED
    assert a_conf == 0.0


def test_z8_05_dry_prepare_only_stops_before_start_forge(tmp_path: Path) -> None:
    """dry_prepare_only runs Auto -> Rarity -> Hammers and stops before START_FORGE."""
    templates_dir = tmp_path / "templates"
    frame_w, frame_h = 400, 300
    pid = "prof_z8_05"
    auto_dlg = _make_textured_patch(100, 36, seed=71, text="AUTO")
    sel_patch = _make_textured_patch(180, 40, seed=72)
    leg_patch = _make_textured_patch(45, 16, seed=73, text="L")
    h_sel_patch = _make_textured_patch(120, 32, seed=74, text="HSEL")
    start_patch = _make_textured_patch(90, 32, seed=75, text="START")

    sha_dlg = _save_template(templates_dir, "dlg.png", auto_dlg)
    sha_sel = _save_template(templates_dir, "sel.png", sel_patch)
    sha_leg = _save_template(templates_dir, "leg.png", leg_patch)
    sha_hsel = _save_template(templates_dir, "hsel.png", h_sel_patch)
    sha_st = _save_template(templates_dir, "st.png", start_patch)
    h_opts_patch = np.full((60, 120, 3), 40, dtype=np.uint8)
    cv2.rectangle(h_opts_patch, (8, 4), (112, 26), (220, 220, 220), -1)
    cv2.putText(h_opts_patch, "20", (42, 22), cv2.FONT_HERSHEY_SIMPLEX, 0.65, (10, 10, 10), 2)
    cv2.rectangle(h_opts_patch, (8, 32), (112, 54), (220, 220, 220), -1)
    cv2.putText(h_opts_patch, "5", (48, 50), cv2.FONT_HERSHEY_SIMPLEX, 0.65, (10, 10, 10), 2)
    sha_hopts = _save_template(templates_dir, "hopts.png", h_opts_patch)

    profile = CalibrationProfile(
        profile_id=pid,
        name="Prepare Dry",
        description="",
        client_width=frame_w,
        client_height=frame_h,
        elements={
            "forge.auto_dialog": _roi("forge.auto_dialog", pid, 20, 20, 100, 36, frame_w, frame_h),
            "forge.rarity_selector": _roi(
                "forge.rarity_selector", pid, 140, 70, 180, 40, frame_w, frame_h
            ),
            "rarity.legendary": _roi("rarity.legendary", pid, 160, 82, 45, 16, frame_w, frame_h),
            "forge.hammer_selector": _roi(
                "forge.hammer_selector", pid, 140, 130, 120, 32, frame_w, frame_h
            ),
            "forge.hammer_quantity_region": _roi(
                "forge.hammer_quantity_region", pid, 265, 130, 60, 32, frame_w, frame_h
            ),
            "forge.hammer_options_region": _roi(
                "forge.hammer_options_region", pid, 140, 164, 120, 60, frame_w, frame_h
            ),
            "forge.start_button": _roi(
                "forge.start_button", pid, 140, 240, 90, 32, frame_w, frame_h
            ),
        },
        references={
            "r1": _ref(
                "r1",
                pid,
                "forge.auto_dialog",
                "dlg.png",
                sha_dlg,
                20,
                20,
                100,
                36,
                frame_w,
                frame_h,
            ),
            "r2": _ref(
                "r2",
                pid,
                "forge.rarity_selector",
                "sel.png",
                sha_sel,
                140,
                70,
                180,
                40,
                frame_w,
                frame_h,
            ),
            "r3": _ref(
                "r3", pid, "rarity.legendary", "leg.png", sha_leg, 160, 82, 45, 16, frame_w, frame_h
            ),
            "r4": _ref(
                "r4",
                pid,
                "forge.hammer_selector",
                "hsel.png",
                sha_hsel,
                140,
                130,
                120,
                32,
                frame_w,
                frame_h,
            ),
            "r4b": _ref(
                "r4b",
                pid,
                "forge.hammer_options_region",
                "hopts.png",
                sha_hopts,
                140,
                164,
                120,
                60,
                frame_w,
                frame_h,
            ),
            "r5": _ref(
                "r5",
                pid,
                "forge.start_button",
                "st.png",
                sha_st,
                140,
                240,
                90,
                32,
                frame_w,
                frame_h,
            ),
        },
    )

    frame = np.full((frame_h, frame_w, 3), 20, dtype=np.uint8)
    frame[20:56, 20:120] = auto_dlg
    frame[70:110, 140:320] = sel_patch
    frame[82:98, 160:205] = leg_patch
    frame[130:162, 140:260] = h_sel_patch
    frame[240:272, 140:230] = start_patch

    frame_h_open = frame.copy()
    frame_h_open[164:224, 140:260] = h_opts_patch

    frame_h_confirmed = frame.copy()
    cv2.rectangle(frame_h_confirmed, (265, 130), (325, 162), (220, 220, 220), -1)
    cv2.putText(
        frame_h_confirmed, "20", (278, 154), cv2.FONT_HERSHEY_SIMPLEX, 0.65, (10, 10, 10), 2
    )

    hammer_state = {"phase": "closed"}

    def _fake_click(*_args, **_kwargs):
        if hammer_state["phase"] == "closed":
            hammer_state["phase"] = "open"
        elif hammer_state["phase"] == "open":
            hammer_state["phase"] = "confirmed"
        return SimpleNamespace(success=True, reason="Stub click", duration_ms=1.0)

    detector = GameStateDetector(
        RecognitionService(templates_dir=templates_dir, cache=TemplateCache())
    )
    sim_backend = SimulatedInputBackend()
    fake_real = MagicMock()
    fake_real.enabled = True
    fake_real.click_at.side_effect = _fake_click
    estop = EmergencyStopController()
    estop._hotkey_registered = True
    executor = ActionExecutor(
        ClickValidator(AutomationGuard(estop)),
        InputAdapter(sim_backend, real_backend=fake_real),
    )
    win = WindowInfo(
        identity=WindowIdentity(
            hwnd=1001,
            pid=2002,
            process_name="IsekaiWaifuOverlord.exe",
            executable_path=None,
            class_name="Unity",
            process_created_at=111,
            session_id="sess_test",
        ),
        title="IsekaiWaifuOverlord",
        geometry=WindowGeometry(0, 0, frame_w, frame_h, 0, 0, frame_w, frame_h),
        state=WindowState(True, False, True, True),
        monitor=MonitorInfo("D1", 0, 0, 1920, 1080, 1920, 1080, True, 96, 100),
        updated_at=datetime.now(),
    )
    wm = MagicMock(spec=WindowManager)
    wm.refresh_window.return_value = win
    wm.get_virtual_screen_bounds.return_value = (0, 0, 1920, 1080)
    engine = ForgeWorkflowEngine(
        detector=detector,
        executor=executor,
        window_manager=wm,
        emergency_stop=estop,
        capture_with_reason_fn=lambda: (
            frame_h_open
            if hammer_state["phase"] == "open"
            else (frame_h_confirmed if hammer_state["phase"] == "confirmed" else frame),
            "OK",
            "sess_test",
        ),
        get_window_fn=lambda: win,
        stabilization_delay_s=0.01,
    )
    auth = AutomationAuthorization(
        mode=ExecutionMode.SINGLE_FORGE_RUN,
        real_execution_authorized=True,
        terms_confirmed=True,
        authorized_profile_id=pid,
        authorized_rarity_id="rarity.legendary",
        authorized_session_id="sess_test",
        authorized_hwnd=1001,
        authorized_pid=2002,
        require_hotkey=False,
    )
    prog = engine.run(
        profile=profile,
        auth=auth,
        desired_rarity_id="rarity.legendary",
        hammer_strategy=HammerStrategy.MAX_AVAILABLE,
        auto_confirm_hammers_for_test=True,
        dry_prepare_only=True,
    )
    assert prog.state == WorkflowState.COMPLETED, prog.reason
    assert prog.forges_started == 0
    assert "START_FORGE" in prog.next_action
    assert "sem consumir martelos" in prog.reason.lower()
