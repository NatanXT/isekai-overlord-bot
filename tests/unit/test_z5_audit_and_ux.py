"""Regression and UI/UX tests for R0.1.0-Z.5 (connection, profile selector, modal, dropdowns, rarity, suggester)."""

from __future__ import annotations

import queue
import time
from datetime import datetime
from pathlib import Path

import customtkinter as ctk
import cv2
import numpy as np

from isekai_bot.core.config import AppConfig, ConfigManager
from isekai_bot.core.exceptions import WindowUnavailableError
from isekai_bot.core.paths import ensure_directories, resolve_app_paths
from isekai_bot.core.state import StateManager
from isekai_bot.platform.windows.window_manager import WindowManager
from isekai_bot.platform.windows.window_models import (
    MonitorInfo,
    WindowCandidate,
    WindowGeometry,
    WindowIdentity,
    WindowInfo,
    WindowState,
)
from isekai_bot.safety.execution_guard import ExecutionGuard
from isekai_bot.ui.components.automation_panel import AutomationPanel
from isekai_bot.ui.components.custom_dialogs import CustomConfirmDialog
from isekai_bot.ui.components.styled_dropdown import StyledDropdown
from isekai_bot.ui.controllers.automation_controller import AutomationController
from isekai_bot.ui.controllers.diagnostics_controller import (
    DiagnosticsController,
    UiCallbacks,
)
from isekai_bot.ui.theme.tokens import DARK_TOKENS
from isekai_bot.vision.calibration.models import CalibrationProfile
from isekai_bot.vision.calibration.smart_suggester import SmartCalibrationSuggester
from isekai_bot.vision.capture_storage import CaptureStorageManager
from isekai_bot.vision.recognition.color_analyzer import ColorAnalyzer
from isekai_bot.vision.recognition.game_state_detector import GameStateDetector
from isekai_bot.vision.recognition.models import (
    BoundingBox,
    ElementRecognitionResult,
    RaritySelectorState,
    RecognitionStatus,
)
from isekai_bot.vision.recognition.recognition_service import RecognitionService
from isekai_bot.vision.screen_capture import ScreenCaptureService, is_frame_black


def _win(hwnd: int = 1001, valid: bool = True) -> WindowInfo:
    return WindowInfo(
        identity=WindowIdentity(
            hwnd=hwnd,
            pid=2002,
            process_name="IsekaiWaifuOverlord.exe",
            executable_path=None,
            class_name="Unity",
            process_created_at=111,
            session_id="s1",
        ),
        title="IsekaiWaifuOverlord",
        geometry=WindowGeometry(0, 0, 800, 600, 0, 0, 800, 600),
        state=WindowState(valid, False, True, valid),
        monitor=MonitorInfo("D1", 0, 0, 1920, 1080, 1920, 1080, True, 96, 100),
        updated_at=datetime.now(),
    )


def test_detect_game_preserves_valid_connection_and_reconnects_after_close(tmp_path: Path) -> None:
    paths = resolve_app_paths(bootstrap_dir=tmp_path / "b", data_root=tmp_path / "d")
    ensure_directories(paths)
    cfg = AppConfig()
    win = _win(1001, True)
    wm = WindowManager()

    state = {"valid": True}

    def _refresh(_ident):
        if not state["valid"]:
            raise WindowUnavailableError("Fechada")
        return win

    wm.refresh_window = _refresh  # type: ignore[method-assign]
    wm.detect_candidates = lambda **_kw: [WindowCandidate(win, "Processo canônico", 100)]  # type: ignore[method-assign]
    wm.is_validated_game_window = lambda *_a, **_kw: True  # type: ignore[method-assign]

    ui_q: queue.Queue = queue.Queue()
    ctrl = DiagnosticsController(
        paths=paths,
        config=cfg,
        config_manager=ConfigManager(paths),
        state_manager=StateManager(),
        window_manager=wm,
        capture_service=ScreenCaptureService(),
        storage_manager=CaptureStorageManager(paths, cfg.storage),
        execution_guard=ExecutionGuard(),
        ui_queue=ui_q,
    )
    msgs: list[str] = []
    ctrl.bind_callbacks(
        UiCallbacks(
            on_windows_loaded=lambda _w, _m: None,
            on_candidates_detected=lambda _c, m: msgs.append(m),
            on_window_updated=lambda _w, _g: None,
            on_capture_completed=lambda _r, _p, _m: None,
            on_capture_saved=lambda _e, _c: None,
            on_storage_updated=lambda _s, _e, _r: None,
            on_storage_message=lambda m, _err: msgs.append(m),
            on_audit_completed=lambda _r, _e: None,
            on_state_changed=lambda _s, _m: None,
        )
    )

    # 1. Connect initially
    ctrl.connect_to_window(win)
    deadline = time.monotonic() + 2.0
    while ctrl.connected_window is None and time.monotonic() < deadline:
        time.sleep(0.02)
    assert ctrl.connected_window is not None
    orig_sess = ctrl.connected_window.identity.session_id

    # 2. Call detect_game_async while connected -> MUST preserve session!
    ctrl.detect_game_async(auto_connect_single=True)
    time.sleep(0.15)
    while not ui_q.empty():
        ui_q.get_nowait()()
    assert ctrl.connected_window is not None
    assert ctrl.connected_window.identity.session_id == orig_sess
    assert any("preservada" in m.lower() for m in msgs)

    # 3. Simulate window closing -> detect_game_async disconnects and reconnects cleanly
    state["valid"] = False
    ctrl.detect_game_async(auto_connect_single=True)
    time.sleep(0.15)
    state["valid"] = True
    ctrl.detect_game_async(auto_connect_single=True)
    deadline = time.monotonic() + 2.0
    while ctrl.connected_window is None and time.monotonic() < deadline:
        time.sleep(0.02)
    assert ctrl.connected_window is not None
    ctrl.shutdown()


def test_styled_dropdown_and_scrollable_confirm_modal(ctk_root: ctk.CTk) -> None:
    top = ctk.CTkToplevel(ctk_root)
    top.geometry("1040x700")
    chosen: list[str] = []
    var = ctk.StringVar(value="Lendário")
    dd = StyledDropdown(
        top,
        tokens=DARK_TOKENS,
        variable=var,
        values=["Lendário", "Mítico", "Sagrado"],
        command=lambda v: chosen.append(v),
    )
    dd.pack()
    dd._step_selection(1)
    assert var.get() == "Mítico"
    assert chosen == ["Mítico"]

    dd.configure(state="disabled")
    dd._step_selection(1)
    assert var.get() == "Mítico"  # Disabled must ignore keyboard step

    # Verify CustomConfirmDialog handles long continuous-cycle message without clipping buttons
    long_msg = "\n".join([f"Linha operacional {i}: detalhe de autorização" for i in range(18)])
    dlg = CustomConfirmDialog(
        top,
        DARK_TOKENS,
        "Confirmar Ciclo Contínuo da Forja",
        long_msg,
        destructive=True,
        confirm_label="Autorizar ciclo contínuo",
    )
    dlg.update_idletasks()
    assert dlg.winfo_height() >= 200
    dlg._finish(False)
    assert dlg._result is False
    top.destroy()


def test_automation_panel_profile_selector_syncs_and_blocks_while_running(
    tmp_path: Path, ctk_root: ctk.CTk
) -> None:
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
    p1 = CalibrationProfile(
        profile_id="p1", name="Principal", description="", client_width=1920, client_height=1080
    )
    p2 = CalibrationProfile(
        profile_id="p2", name="Secundário", description="", client_width=1280, client_height=720
    )
    selected: list[str] = []

    top = ctk.CTkToplevel(ctk_root)
    panel = AutomationPanel(
        top,
        tokens=DARK_TOKENS,
        controller=ctrl,
        get_active_profile=lambda: p1,
        get_connected_window=_win,
        stop_monitoring_if_active=lambda: None,
        on_toast=lambda _m, _l: None,
        list_profiles=lambda: [p1, p2],
        on_select_profile=lambda pid: selected.append(pid),
    )
    panel.refresh_readiness()
    assert "Secundário (1280x720)" in panel._profile_dropdown.cget("values")
    panel._on_profile_chosen("Secundário (1280x720)")
    assert selected == ["p2"]
    top.destroy()
    ctrl.shutdown()


def test_contextual_rarity_multiple_options_detected_as_open() -> None:
    def _det(eid: str, box: BoundingBox) -> ElementRecognitionResult:
        return ElementRecognitionResult(
            element_id=eid,
            friendly_name=eid,
            status=RecognitionStatus.DETECTED,
            detected_box=box,
            score=0.92,
            session_id="s1",
            frame_id="f1",
        )

    # Even if forge.rarity_options_region static template missed, multiple rarities visible = OPEN!
    res = GameStateDetector._inspect_rarity_state(
        {
            "forge.rarity_selector": _det("forge.rarity_selector", BoundingBox(100, 100, 120, 30)),
            "rarity.legendary": _det("rarity.legendary", BoundingBox(100, 140, 120, 26)),
            "rarity.mythic": _det("rarity.mythic", BoundingBox(100, 170, 120, 26)),
            "rarity.sacred": _det("rarity.sacred", BoundingBox(100, 200, 120, 26)),
        },
        "rarity.mythic",
    )
    assert res.state == RaritySelectorState.DESIRED_AVAILABLE
    assert res.option_box == BoundingBox(100, 170, 120, 26)


def test_smart_suggester_and_black_frame_validation() -> None:
    black = np.zeros((200, 300, 3), dtype=np.uint8)
    assert is_frame_black(black) is True

    scene = np.full((400, 600, 3), 25, dtype=np.uint8)
    cv2.rectangle(scene, (100, 40), (500, 360), (80, 80, 90), 2)
    cv2.rectangle(scene, (140, 120), (320, 160), (140, 140, 160), 2)
    cv2.rectangle(scene, (200, 280), (400, 330), (60, 180, 80), -1)
    assert is_frame_black(scene) is False

    suggester = SmartCalibrationSuggester()
    sugs = suggester.suggest_for_context(scene, "Menu Auto")
    assert any(s.element_id == "forge.auto_dialog" for s in sugs)
    assert any(s.element_id == "forge.start_button" for s in sugs)
