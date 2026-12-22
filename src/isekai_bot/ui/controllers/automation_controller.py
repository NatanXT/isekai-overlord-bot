"""Controller coordinating forge automation workflows, safety guards, and UI state."""

from __future__ import annotations

import logging
import queue
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime

from isekai_bot.automation.action_executor import ActionExecutor
from isekai_bot.automation.click_validation import ClickValidator
from isekai_bot.automation.forge_workflow import ForgeWorkflowEngine, assess_forge_readiness
from isekai_bot.automation.input_adapter import InputAdapter, SimulatedInputBackend
from isekai_bot.automation.models import (
    EquipmentPolicy,
    ExecutionMode,
    ForgeReadinessReport,
    ForgeWorkflowProgress,
    HammerStrategy,
    WorkflowState,
)
from isekai_bot.automation.session_history import SessionHistoryStore
from isekai_bot.platform.windows.input_backend import WindowsInputBackend
from isekai_bot.platform.windows.window_manager import WindowManager
from isekai_bot.platform.windows.window_models import WindowInfo
from isekai_bot.safety.automation_guard import AutomationAuthorization, AutomationGuard
from isekai_bot.safety.emergency_stop import EmergencyStopController
from isekai_bot.vision.calibration.models import CalibrationProfile
from isekai_bot.vision.recognition.game_state_detector import GameStateDetector
from isekai_bot.vision.recognition.recognition_service import RecognitionService

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class AutomationUiCallbacks:
    """UI callbacks for the Automation tab."""

    on_progress: Callable[[ForgeWorkflowProgress], None]
    on_readiness_updated: Callable[[ForgeReadinessReport], None]
    on_running_changed: Callable[[bool], None]
    on_message: Callable[[str, str], None]
    on_emergency_changed: Callable[[str], None] | None = None


class AutomationController:
    """Manages a single active forge workflow, real input authorization, and F8 emergency stop."""

    def __init__(
        self,
        recognition_service: RecognitionService,
        state_detector: GameStateDetector,
        window_manager: WindowManager,
        capture_with_reason_fn: Callable[[], tuple[object | None, str | None, str]],
        get_window_fn: Callable[[], WindowInfo | None],
        ui_queue: queue.Queue[Callable[[], None]],
        enable_global_hotkey: bool = True,
        session_history: SessionHistoryStore | None = None,
    ) -> None:
        self._recognition = recognition_service
        self._detector = state_detector
        self._window_manager = window_manager
        self._capture_with_reason = capture_with_reason_fn
        self._get_window = get_window_fn
        self._ui_queue = ui_queue
        self._session_history = session_history

        self._emergency_stop = EmergencyStopController()
        self._guard = AutomationGuard(self._emergency_stop)
        self._sim_backend = SimulatedInputBackend()
        self._win_backend = WindowsInputBackend(enabled=False)
        self._input_adapter = InputAdapter(self._sim_backend, self._win_backend)
        self._validator = ClickValidator(self._guard)
        self._executor = ActionExecutor(self._validator, self._input_adapter)

        self._executor_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="isekai-auto")
        self._callbacks: AutomationUiCallbacks | None = None
        self._lock = threading.RLock()
        self._running = False
        self._closing = False
        self._active_engine: ForgeWorkflowEngine | None = None
        self._last_progress: ForgeWorkflowProgress | None = None

        self._emergency_stop.register_listener(self._on_emergency_triggered)
        if enable_global_hotkey:
            self._emergency_stop.start_global_hotkey()

    def bind_callbacks(self, callbacks: AutomationUiCallbacks) -> None:
        self._callbacks = callbacks

    @property
    def is_running(self) -> bool:
        with self._lock:
            return self._running

    @property
    def emergency_stop(self) -> EmergencyStopController:
        return self._emergency_stop

    @property
    def simulated_backend(self) -> SimulatedInputBackend:
        return self._sim_backend

    @property
    def last_progress(self) -> ForgeWorkflowProgress | None:
        return self._last_progress

    def _post_ui(self, fn: Callable[[], None]) -> None:
        if not self._closing:
            self._ui_queue.put(fn)

    def _notify(self, msg: str, level: str = "info") -> None:
        self._post_ui(
            lambda m=msg, lvl=level: (
                self._callbacks.on_message(m, lvl)
                if self._callbacks and not self._closing
                else None
            )
        )

    def _on_emergency_triggered(self, reason: str) -> None:
        self._win_backend.set_enabled(False)
        with self._lock:
            if self._active_engine is not None:
                self._active_engine.stop()
        self._notify(reason, "error")
        self._post_ui(
            lambda r=reason: (
                self._callbacks.on_emergency_changed(r)
                if self._callbacks
                and self._callbacks.on_emergency_changed is not None
                and not self._closing
                else None
            )
        )

    def assess_readiness(
        self,
        profile: CalibrationProfile | None,
        desired_rarity_id: str | None = None,
        equipment_policy: EquipmentPolicy = EquipmentPolicy.OBSERVE_ONLY,
    ) -> ForgeReadinessReport:
        report = assess_forge_readiness(
            profile=profile,
            recognition_service=self._recognition,
            desired_rarity_id=desired_rarity_id,
            equipment_policy=equipment_policy,
        )
        self._post_ui(
            lambda r=report: (
                self._callbacks.on_readiness_updated(r)
                if self._callbacks and not self._closing
                else None
            )
        )
        return report

    def get_session_history(self):
        if self._session_history is None:
            return []
        return self._session_history.load_all()

    def start_workflow(
        self,
        profile: CalibrationProfile,
        auth: AutomationAuthorization,
        desired_rarity_id: str | None = None,
        hammer_strategy: HammerStrategy = HammerStrategy.MAX_AVAILABLE,
        custom_hammer_quantity: int | None = None,
        stabilization_delay_s: float = 0.6,
        max_attempts: int = 2,
        focus_wait_timeout_s: float = 30.0,
        auto_confirm_hammers_for_test: bool = False,
        dry_prepare_only: bool = False,
    ) -> bool:
        if self._emergency_stop.is_triggered:
            self._notify(
                "Parada de emergência acionada; rearmes a emergência antes de iniciar.",
                "error",
            )
            return False
        with self._lock:
            if self._closing or self._running:
                self._notify("Já existe um workflow operacional em execução.", "warning")
                return False
            self._running = True

        use_real = (
            auth.mode != ExecutionMode.SIMULATION
            and auth.real_execution_authorized
            and auth.terms_confirmed
        )
        self._win_backend.set_enabled(use_real)

        engine = ForgeWorkflowEngine(
            detector=self._detector,
            executor=self._executor,
            window_manager=self._window_manager,
            emergency_stop=self._emergency_stop,
            capture_with_reason_fn=self._capture_with_reason,
            get_window_fn=self._get_window,
            stabilization_delay_s=stabilization_delay_s,
            max_attempts_per_step=max_attempts,
            focus_wait_timeout_s=focus_wait_timeout_s,
            on_progress=self._handle_engine_progress,
        )
        with self._lock:
            self._active_engine = engine

        self._post_ui(
            lambda: (
                self._callbacks.on_running_changed(True)
                if self._callbacks and not self._closing
                else None
            )
        )
        self._executor_pool.submit(
            self._run_engine_worker,
            engine,
            profile,
            auth,
            desired_rarity_id,
            hammer_strategy,
            custom_hammer_quantity,
            auto_confirm_hammers_for_test,
            dry_prepare_only,
        )
        return True

    def _handle_engine_progress(self, progress: ForgeWorkflowProgress) -> None:
        self._last_progress = progress
        self._post_ui(
            lambda p=progress: (
                self._callbacks.on_progress(p) if self._callbacks and not self._closing else None
            )
        )

    def _run_engine_worker(
        self,
        engine: ForgeWorkflowEngine,
        profile: CalibrationProfile,
        auth: AutomationAuthorization,
        desired_rarity_id: str | None,
        hammer_strategy: HammerStrategy,
        custom_hammer_quantity: int | None,
        auto_confirm_hammers_for_test: bool,
        dry_prepare_only: bool = False,
    ) -> None:
        started_at = datetime.now().isoformat(timespec="seconds")
        try:
            if auth.mode == ExecutionMode.CONTINUOUS_CYCLE:
                final_prog = engine.run_continuous(
                    profile=profile,
                    auth=auth,
                    desired_rarity_id=desired_rarity_id,
                    hammer_strategy=hammer_strategy,
                    custom_hammer_quantity=custom_hammer_quantity,
                )
            else:
                final_prog = engine.run(
                    profile=profile,
                    auth=auth,
                    desired_rarity_id=desired_rarity_id,
                    hammer_strategy=hammer_strategy,
                    custom_hammer_quantity=custom_hammer_quantity,
                    auto_confirm_hammers_for_test=auto_confirm_hammers_for_test,
                    dry_prepare_only=dry_prepare_only,
                )
            if self._session_history is not None:
                self._session_history.append_progress(
                    progress=final_prog,
                    started_at=started_at,
                    profile_id=profile.profile_id,
                    rarity_id=desired_rarity_id,
                )
            level = (
                "success"
                if final_prog.state == WorkflowState.COMPLETED
                else "warning"
                if final_prog.state in (WorkflowState.PAUSED, WorkflowState.STOPPED)
                else "error"
            )
            self._notify(final_prog.reason, level)
        except Exception as exc:
            logger.exception("Erro no workflow de automação: %s", exc)
            self._notify(f"Erro no workflow: {exc}", "error")
        finally:
            self._win_backend.set_enabled(False)
            with self._lock:
                self._running = False
                self._active_engine = None
            self._post_ui(
                lambda: (
                    self._callbacks.on_running_changed(False)
                    if self._callbacks and not self._closing
                    else None
                )
            )

    def pause(self) -> None:
        with self._lock:
            if self._active_engine is not None:
                self._active_engine.pause()

    def resume(self) -> None:
        with self._lock:
            if self._active_engine is not None:
                self._active_engine.resume()

    def stop(self, reason: str = "Workflow interrompido.") -> None:
        self._win_backend.set_enabled(False)
        with self._lock:
            if self._active_engine is not None:
                self._active_engine.stop()
        logger.info(reason)

    def confirm_manual_hammers(self) -> None:
        with self._lock:
            if self._active_engine is not None:
                self._active_engine.confirm_manual_hammers()

    def reset_emergency_stop(self) -> None:
        self._emergency_stop.reset()
        self._notify("Segurança rearmada manualmente.", "info")
        self._post_ui(
            lambda: (
                self._callbacks.on_emergency_changed("Segurança rearmada.")
                if self._callbacks
                and self._callbacks.on_emergency_changed is not None
                and not self._closing
                else None
            )
        )

    def shutdown(self) -> None:
        self._closing = True
        self._win_backend.set_enabled(False)
        with self._lock:
            if self._active_engine is not None:
                self._active_engine.stop()
        self._emergency_stop.stop_global_hotkey()
        self._executor_pool.shutdown(wait=False, cancel_futures=True)
