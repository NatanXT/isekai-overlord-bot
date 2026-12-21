"""Controller for visual recognition, game state detection, and bounded dry-run monitoring."""

from __future__ import annotations

import logging
import queue
import threading
import uuid
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass

import numpy as np

from isekai_bot.platform.windows.window_models import WindowInfo
from isekai_bot.vision.calibration.models import CalibrationProfile
from isekai_bot.vision.recognition.decision_engine import DecisionEngine
from isekai_bot.vision.recognition.game_state_detector import GameStateDetector
from isekai_bot.vision.recognition.models import (
    GameStateSnapshot,
    ProfileReadinessReport,
    ProposedActionDecision,
)
from isekai_bot.vision.recognition.recognition_service import RecognitionService

logger = logging.getLogger(__name__)

MAX_CONSECUTIVE_CAPTURE_FAILURES = 3


@dataclass(slots=True)
class RecognitionUiCallbacks:
    """UI callback hooks for the recognition tab."""

    on_analysis_completed: Callable[
        [np.ndarray, GameStateSnapshot, ProposedActionDecision, str], None
    ]
    on_readiness_updated: Callable[[ProfileReadinessReport | None], None]
    on_monitoring_changed: Callable[[bool, str], None]
    on_message: Callable[[str, str], None]
    on_results_invalidated: Callable[[str], None] | None = None


class RecognitionController:
    """Coordinates dry-run recognition analysis and bounded live monitoring."""

    def __init__(
        self,
        recognition_service: RecognitionService,
        state_detector: GameStateDetector,
        decision_engine: DecisionEngine,
        ui_queue: queue.Queue[Callable[[], None]],
    ) -> None:
        self._recognition = recognition_service
        self._detector = state_detector
        self._decision = decision_engine
        self._ui_queue = ui_queue
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="isekai-rec")
        self._callbacks: RecognitionUiCallbacks | None = None
        self._lock = threading.RLock()
        self._generation = 0
        self._in_flight = False
        self._monitoring = False
        self._closing = False
        self._consecutive_capture_failures = 0
        self._last_snapshot: GameStateSnapshot | None = None
        self._last_decision: ProposedActionDecision | None = None
        self._active_future: Future[None] | None = None

    @property
    def recognition_service(self) -> RecognitionService:
        return self._recognition

    def bind_callbacks(self, callbacks: RecognitionUiCallbacks) -> None:
        self._callbacks = callbacks

    @property
    def is_monitoring(self) -> bool:
        with self._lock:
            return self._monitoring

    @property
    def last_snapshot(self) -> GameStateSnapshot | None:
        return self._last_snapshot

    @property
    def last_decision(self) -> ProposedActionDecision | None:
        return self._last_decision

    @property
    def consecutive_capture_failures(self) -> int:
        with self._lock:
            return self._consecutive_capture_failures

    def _post_ui(self, fn: Callable[[], None]) -> None:
        if not self._closing:
            self._ui_queue.put(fn)

    def _notify(self, message: str, level: str = "info") -> None:
        self._post_ui(
            lambda m=message, lvl=level: (
                self._callbacks.on_message(m, lvl)
                if self._callbacks and not self._closing
                else None
            )
        )

    def inspect_readiness(
        self,
        profile: CalibrationProfile | None,
        window: WindowInfo | None = None,
    ) -> ProfileReadinessReport | None:
        report = (
            self._recognition.inspect_profile_readiness(profile, window=window) if profile else None
        )
        self._post_ui(
            lambda r=report: (
                self._callbacks.on_readiness_updated(r)
                if self._callbacks and not self._closing
                else None
            )
        )
        return report

    def invalidate_session(self, reason: str = "Sessão invalidada.") -> None:
        """Stop monitoring, clear stale results, and bump generation."""
        with self._lock:
            self._generation += 1
            was_monitoring = self._monitoring
            self._monitoring = False
            self._consecutive_capture_failures = 0
            self._last_snapshot = None
            self._last_decision = None
        if was_monitoring:
            self._post_ui(
                lambda r=reason: (
                    self._callbacks.on_monitoring_changed(False, r)
                    if self._callbacks and not self._closing
                    else None
                )
            )
        self._post_ui(
            lambda r=reason: (
                self._callbacks.on_results_invalidated(r)
                if self._callbacks
                and self._callbacks.on_results_invalidated is not None
                and not self._closing
                else None
            )
        )

    def analyze_live_async(
        self,
        capture_with_reason_fn: Callable[[], tuple[object | None, str | None, str]],
        profile: CalibrationProfile,
        source_label: str,
        get_window_fn: Callable[[], WindowInfo | None],
        selected_rarity_element_id: str | None = None,
    ) -> bool:
        """Capture and analyze a live frame entirely on the background worker."""
        if self._closing:
            return False
        with self._lock:
            if self._in_flight:
                return False
            self._in_flight = True
            gen = self._generation

        self._active_future = self._executor.submit(
            self._run_live_capture_and_analysis,
            capture_with_reason_fn,
            profile,
            source_label,
            get_window_fn,
            selected_rarity_element_id,
            gen,
        )
        return True

    def _run_live_capture_and_analysis(
        self,
        capture_with_reason_fn: Callable[[], tuple[object | None, str | None, str]],
        profile: CalibrationProfile,
        source_label: str,
        get_window_fn: Callable[[], WindowInfo | None],
        selected_rarity_element_id: str | None,
        gen: int,
    ) -> None:
        try:
            raw_frame, err_reason, sess_id = capture_with_reason_fn()
            with self._lock:
                if self._closing or self._generation != gen:
                    return
                if raw_frame is None:
                    self._consecutive_capture_failures += 1
                    failures = self._consecutive_capture_failures
                    is_mon = self._monitoring
                else:
                    self._consecutive_capture_failures = 0
                    failures = 0
                    is_mon = self._monitoring

            if raw_frame is None:
                reason = err_reason or "Captura ao vivo indisponível."
                self._notify(f"Captura não analisada: {reason}", "warning")
                lowered = reason.lower()
                fatal_state = any(
                    kw in lowered
                    for kw in ("minimizad", "desconect", "indisponível", "divergente", "alterada")
                )
                if is_mon and (fatal_state or failures >= MAX_CONSECUTIVE_CAPTURE_FAILURES):
                    self.stop_monitoring(f"Monitoramento pausado: {reason}")
                return

            frame_bgr = np.asarray(raw_frame, dtype=np.uint8).copy()
            window = get_window_fn()
            frame_id = f"frm_{uuid.uuid4().hex[:10]}"
            self._run_analysis_core(
                frame_bgr=frame_bgr,
                profile=profile,
                source_label=source_label,
                session_id=sess_id,
                frame_id=frame_id,
                window=window,
                selected_rarity_element_id=selected_rarity_element_id,
                is_offline=False,
                gen=gen,
            )
        except Exception as exc:
            logger.exception("Falha na captura/análise ao vivo: %s", exc)
            self._notify(f"Erro no reconhecimento ao vivo: {exc}", "error")
        finally:
            with self._lock:
                self._in_flight = False

    def analyze_frame_async(
        self,
        frame_bgr: np.ndarray,
        profile: CalibrationProfile,
        source_label: str,
        session_id: str = "",
        window: WindowInfo | None = None,
        selected_rarity_element_id: str | None = None,
        is_offline: bool = False,
    ) -> bool:
        """Submit an already-loaded frame for background recognition; skips if busy."""
        if self._closing:
            return False
        with self._lock:
            if self._in_flight:
                return False
            self._in_flight = True
            gen = self._generation

        frame_copy = frame_bgr.copy()
        frame_id = f"frm_{uuid.uuid4().hex[:10]}"
        self._active_future = self._executor.submit(
            self._run_analysis,
            frame_copy,
            profile,
            source_label,
            session_id,
            frame_id,
            window,
            selected_rarity_element_id,
            is_offline,
            gen,
        )
        return True

    def _run_analysis(
        self,
        frame_bgr: np.ndarray,
        profile: CalibrationProfile,
        source_label: str,
        session_id: str,
        frame_id: str,
        window: WindowInfo | None,
        selected_rarity_element_id: str | None,
        is_offline: bool,
        gen: int,
    ) -> None:
        try:
            self._run_analysis_core(
                frame_bgr=frame_bgr,
                profile=profile,
                source_label=source_label,
                session_id=session_id,
                frame_id=frame_id,
                window=window,
                selected_rarity_element_id=selected_rarity_element_id,
                is_offline=is_offline,
                gen=gen,
            )
        except Exception as exc:
            logger.exception("Falha na análise de reconhecimento: %s", exc)
            self._notify(f"Erro no reconhecimento visual: {exc}", "error")
        finally:
            with self._lock:
                self._in_flight = False

    def _run_analysis_core(
        self,
        frame_bgr: np.ndarray,
        profile: CalibrationProfile,
        source_label: str,
        session_id: str,
        frame_id: str,
        window: WindowInfo | None,
        selected_rarity_element_id: str | None,
        is_offline: bool,
        gen: int,
    ) -> None:
        snapshot = self._detector.detect_state(
            frame_bgr=frame_bgr,
            profile=profile,
            session_id=session_id,
            frame_id=frame_id,
            window=window,
            selected_rarity_element_id=selected_rarity_element_id,
            is_offline=is_offline,
        )
        decision = self._decision.decide(
            snapshot=snapshot,
            selected_rarity_element_id=selected_rarity_element_id,
        )
        with self._lock:
            if self._closing or self._generation != gen:
                return
            self._last_snapshot = snapshot
            self._last_decision = decision

        self._post_ui(
            lambda f=frame_bgr, s=snapshot, d=decision, lbl=source_label, g=gen: self._apply_result(
                f, s, d, lbl, g
            )
        )

    def _apply_result(
        self,
        frame_bgr: np.ndarray,
        snapshot: GameStateSnapshot,
        decision: ProposedActionDecision,
        source_label: str,
        gen: int,
    ) -> None:
        with self._lock:
            if self._closing or self._generation != gen:
                return
        if self._callbacks:
            self._callbacks.on_analysis_completed(frame_bgr, snapshot, decision, source_label)

    def start_monitoring(self) -> None:
        with self._lock:
            if self._monitoring:
                return
            self._consecutive_capture_failures = 0
            self._monitoring = True
        self._post_ui(
            lambda: (
                self._callbacks.on_monitoring_changed(
                    True, "Monitoramento visual ativo (Modo Simulação)."
                )
                if self._callbacks and not self._closing
                else None
            )
        )

    def stop_monitoring(self, reason: str = "Monitoramento parado.") -> None:
        with self._lock:
            if not self._monitoring:
                return
            self._monitoring = False
            self._generation += 1
        self._post_ui(
            lambda r=reason: (
                self._callbacks.on_monitoring_changed(False, r)
                if self._callbacks and not self._closing
                else None
            )
        )

    def shutdown(self) -> None:
        self._closing = True
        with self._lock:
            self._monitoring = False
            self._generation += 1
        self._executor.shutdown(wait=False, cancel_futures=True)
