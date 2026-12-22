"""Thread-safe application controller for diagnostics, storage, and audit export."""

from __future__ import annotations

import contextlib
import logging
import queue
import threading
import uuid
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, replace
from pathlib import Path

from isekai_bot import RELEASE_ID
from isekai_bot.core.config import AppConfig, ConfigManager, StorageSettings
from isekai_bot.core.exceptions import (
    CaptureError,
    IsekaiBotError,
    SafetyGuardError,
    WindowIdentityMismatchError,
    WindowMinimizedError,
    WindowUnavailableError,
)
from isekai_bot.core.paths import (
    AppPaths,
    ensure_directories,
    resolve_app_paths,
    validate_data_root_path,
)
from isekai_bot.core.resources import get_process_working_set_mb
from isekai_bot.core.state import AppState, StateManager
from isekai_bot.platform.windows.window_manager import WindowManager
from isekai_bot.platform.windows.window_models import WindowCandidate, WindowIdentity, WindowInfo
from isekai_bot.review.exporter import (
    ExportReviewOptions,
    ExportReviewResult,
    export_review_package,
)
from isekai_bot.safety.execution_guard import ExecutionGuard
from isekai_bot.vision.capture_storage import (
    CaptureStorageManager,
    CleanupPlan,
    CleanupResult,
    ManagedCaptureEntry,
    StorageStats,
)
from isekai_bot.vision.image_models import CaptureResult
from isekai_bot.vision.screen_capture import ScreenCaptureService

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class UiCallbacks:
    """Hooks invoked on the UI thread when controller state or data updates."""

    on_windows_loaded: Callable[[list[WindowInfo], str], None]
    on_candidates_detected: Callable[[list[WindowCandidate], str], None]
    on_window_updated: Callable[[WindowInfo | None, bool], None]
    on_capture_completed: Callable[[CaptureResult | None, str | None, str], None]
    on_capture_saved: Callable[[ManagedCaptureEntry, CleanupResult | None], None]
    on_storage_updated: Callable[[StorageStats, list[ManagedCaptureEntry], float | None], None]
    on_storage_message: Callable[[str, bool], None]
    on_audit_completed: Callable[[ExportReviewResult | None, str | None], None]
    on_state_changed: Callable[[AppState, str], None]


class DiagnosticsController:
    """Coordinates window sessions, visual capture, storage retention, and audit export."""

    def __init__(
        self,
        paths: AppPaths,
        config: AppConfig,
        config_manager: ConfigManager,
        state_manager: StateManager,
        window_manager: WindowManager,
        capture_service: ScreenCaptureService,
        storage_manager: CaptureStorageManager,
        execution_guard: ExecutionGuard,
        ui_queue: queue.Queue[Callable[[], None]],
    ) -> None:
        self._paths = paths
        self._config = config
        self._config_manager = config_manager
        self._state_manager = state_manager
        self._window_manager = window_manager
        self._capture_service = capture_service
        self._storage_manager = storage_manager
        self._execution_guard = execution_guard
        self._ui_queue = ui_queue
        self._executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="isekai-worker")
        self._callbacks: UiCallbacks | None = None

        self._session_lock = threading.RLock()
        self._session_generation = 0
        self._session_id: str | None = None
        self._closing = False

        self._available_windows: list[WindowInfo] = []
        self._connected_identity: WindowIdentity | None = None
        self._connected_window: WindowInfo | None = None
        self._connected_is_validated_game = False
        self._last_capture: CaptureResult | None = None
        self._last_audit: ExportReviewResult | None = None
        self._active_capture_future: Future[None] | None = None
        self._active_export_future: Future[None] | None = None

        self._state_manager.subscribe(
            lambda snap: self._post_ui(
                lambda s=snap.state, m=snap.message: (
                    self._callbacks.on_state_changed(s, m)
                    if self._callbacks and not self._closing
                    else None
                )
            )
        )

    def bind_callbacks(self, callbacks: UiCallbacks) -> None:
        self._callbacks = callbacks

    @property
    def paths(self) -> AppPaths:
        return self._paths

    @property
    def config(self) -> AppConfig:
        return self._config

    @property
    def state(self) -> AppState:
        return self._state_manager.current

    @property
    def session_id(self) -> str | None:
        with self._session_lock:
            return self._session_id

    @property
    def session_generation(self) -> int:
        with self._session_lock:
            return self._session_generation

    @property
    def connected_window(self) -> WindowInfo | None:
        return self._connected_window

    @property
    def connected_identity(self) -> WindowIdentity | None:
        return self._connected_identity

    @property
    def connected_is_validated_game(self) -> bool:
        return self._connected_is_validated_game

    @property
    def last_capture(self) -> CaptureResult | None:
        return self._last_capture

    @property
    def last_audit(self) -> ExportReviewResult | None:
        return self._last_audit

    def register_own_hwnd(self, hwnd: int) -> None:
        self._window_manager.register_own_hwnd(hwnd)

    def _post_ui(self, fn: Callable[[], None]) -> None:
        if not self._closing:
            self._ui_queue.put(fn)

    def _is_session_current(self, gen: int, sess_id: str | None) -> bool:
        with self._session_lock:
            return (
                not self._closing
                and self._session_generation == gen
                and self._session_id == sess_id
            )

    def refresh_windows_async(self, game_only: bool = True) -> None:
        """Enumerate windows in a background worker, optionally filtering to validated game."""
        if self._closing or self.state == AppState.CAPTURING:
            return
        self._executor.submit(self._run_refresh_windows, game_only)

    def _run_refresh_windows(self, game_only: bool) -> None:
        try:
            all_windows = self._window_manager.list_windows(
                excluded_processes=self._config.window_detection.excluded_processes
            )
            if game_only:
                candidates = self._window_manager.detect_candidates(
                    target_titles=self._config.window_detection.expected_titles,
                    expected_process_names=self._config.window_detection.expected_process_names,
                    excluded_processes=self._config.window_detection.excluded_processes,
                )
                windows = [c.window for c in candidates]
                msg = (
                    f"{len(windows)} janela(s) do jogo encontrada(s)."
                    if windows
                    else "Nenhuma janela do jogo localizada (filtro: Somente jogo)."
                )
            else:
                windows = all_windows
                msg = f"{len(windows)} janela(s) visível(is) listada(s) para diagnóstico."

            self._available_windows = windows
            logger.info("Enumeração concluída: %s", msg)
            self._post_ui(
                lambda w=windows, m=msg: (
                    self._callbacks.on_windows_loaded(w, m)
                    if self._callbacks and not self._closing
                    else None
                )
            )
        except Exception as exc:
            err = str(exc)
            logger.exception("Erro ao enumerar janelas.")
            self._state_manager.transition_to(
                AppState.ERROR,
                message="Falha ao enumerar janelas do Windows.",
                error=err,
            )

    def detect_game_async(self, auto_connect_single: bool = False) -> None:
        """Idempotently detect canonical game windows without dropping valid sessions."""
        if self._closing or self.state in (AppState.CAPTURING, AppState.DETECTING):
            return
        with self._session_lock:
            existing_ident = self._connected_identity
            existing_win = self._connected_window

        if existing_ident is not None:
            self._executor.submit(
                self._run_idempotent_detect, existing_ident, existing_win, auto_connect_single
            )
            return

        self._state_manager.transition_to(
            AppState.DETECTING,
            message="Buscando janela canônica do jogo...",
        )
        self._executor.submit(self._run_detect_game, auto_connect_single)

    def _run_idempotent_detect(
        self,
        existing_ident: WindowIdentity,
        existing_win: WindowInfo | None,
        auto_connect_single: bool,
    ) -> None:
        try:
            refreshed_raw = self._window_manager.refresh_window(existing_ident)
            refreshed = replace(
                refreshed_raw,
                identity=replace(refreshed_raw.identity, session_id=existing_ident.session_id),
            )
            if refreshed.state.is_valid and refreshed.state.is_visible:
                is_game = self._window_manager.is_validated_game_window(
                    refreshed,
                    expected_process_names=self._config.window_detection.expected_process_names,
                    expected_titles=self._config.window_detection.expected_titles,
                )
                with self._session_lock:
                    if (
                        self._connected_identity is not None
                        and self._connected_identity.hwnd == existing_ident.hwnd
                    ):
                        self._connected_window = refreshed
                        self._connected_is_validated_game = is_game
                msg = f"Conexão ativa preservada: '{refreshed.title}' (HWND={refreshed.identity.hwnd})."
                logger.info(msg)
                self._post_ui(
                    lambda w=refreshed, g=is_game, m=msg: (
                        (
                            self._callbacks.on_window_updated(w, g),
                            self._callbacks.on_storage_message(m, False),
                        )
                        if self._callbacks and not self._closing
                        else None
                    )
                )
                return
        except (WindowUnavailableError, WindowIdentityMismatchError):
            logger.info("Janela anteriormente conectada foi encerrada ou invalidada; reconectando.")
            self.disconnect()
            self._state_manager.transition_to(
                AppState.DETECTING,
                message="Janela anterior encerrada. Buscando jogo...",
            )
            self._run_detect_game(auto_connect_single)
            return
        except Exception as exc:
            logger.warning("Falha transitória ao verificar conexão ativa (preservando): %s", exc)
            if existing_win is not None:
                self._post_ui(
                    lambda m="Falha ao atualizar janela; sessão anterior preservada.": (
                        self._callbacks.on_storage_message(m, True)
                        if self._callbacks and not self._closing
                        else None
                    )
                )
            return

    def _run_detect_game(self, auto_connect_single: bool = False) -> None:
        try:
            candidates = self._window_manager.detect_candidates(
                target_titles=self._config.window_detection.expected_titles,
                expected_process_names=self._config.window_detection.expected_process_names,
                excluded_processes=self._config.window_detection.excluded_processes,
            )
            self._available_windows = [c.window for c in candidates]
            logger.info("Detecção canônica concluída: %d candidata(s) válida(s).", len(candidates))

            if len(candidates) == 1:
                cand = candidates[0].window
                msg = f"Jogo localizado: {cand.title} ({cand.identity.process_name}). " + (
                    "Conectando..." if auto_connect_single else "Clique em Conectar."
                )
            elif len(candidates) > 1:
                msg = f"{len(candidates)} janelas candidatas do jogo encontradas. Selecione e conecte."
            else:
                msg = "Jogo não localizado. Abra Isekai: Waifu Overlord pela Steam e atualize."

            self._state_manager.transition_to(AppState.DISCONNECTED, message=msg)
            self._post_ui(
                lambda c=candidates, m=msg: (
                    self._callbacks.on_candidates_detected(c, m)
                    if self._callbacks and not self._closing
                    else None
                )
            )
            if auto_connect_single and len(candidates) == 1:
                self.connect_to_window(candidates[0].window)
        except Exception as exc:
            err = str(exc)
            logger.exception("Erro ao detectar janelas do jogo.")
            self._state_manager.transition_to(
                AppState.ERROR,
                message="Erro durante a detecção do jogo.",
                error=err,
            )

    def connect_to_window(self, window: WindowInfo | None) -> None:
        """Connect to a selected window and start a new connection session."""
        if self._closing or window is None:
            return
        with self._session_lock:
            if self._connected_identity is not None:
                if self._connected_identity.hwnd == window.identity.hwnd:
                    logger.info(
                        "Janela HWND=%s já está conectada; preservando sessão.",
                        window.identity.hwnd,
                    )
                    return
                # Target changed: revoke previous session before connecting new target
                self._connected_identity = None
                self._connected_window = None
                self._connected_is_validated_game = False
            self._session_generation += 1
            new_gen = self._session_generation
            new_session_id = uuid.uuid4().hex[:12]
            self._session_id = new_session_id

        self._executor.submit(self._run_connect, window.identity, new_gen, new_session_id)

    def _run_connect(self, identity: WindowIdentity, gen: int, sess_id: str) -> None:
        try:
            refreshed = self._window_manager.refresh_window(identity)
            if not refreshed.state.is_visible:
                raise WindowUnavailableError("A janela selecionada não está visível.")

            is_game = self._window_manager.is_validated_game_window(
                refreshed,
                expected_process_names=self._config.window_detection.expected_process_names,
                expected_titles=self._config.window_detection.expected_titles,
            )
            bound_identity = replace(refreshed.identity, session_id=sess_id)
            bound_window = replace(refreshed, identity=bound_identity)

            with self._session_lock:
                if not self._is_session_current(gen, sess_id):
                    return
                self._connected_identity = bound_identity
                self._connected_window = bound_window
                self._connected_is_validated_game = is_game
                self._last_capture = None

            status_msg = (
                f"Conectado ao jogo '{bound_window.title}'."
                if is_game
                else f"Conectado em modo diagnóstico genérico: '{bound_window.title}' (não validado como jogo)."
            )
            logger.info(
                "Sessão %s iniciada: '%s' (HWND=%s, PID=%s, Processo=%s, jogo_validado=%s).",
                sess_id,
                bound_window.title,
                bound_window.identity.hwnd,
                bound_window.identity.pid,
                bound_window.identity.process_name or "Desconhecido",
                is_game,
            )
            self._state_manager.transition_to(AppState.CONNECTED, message=status_msg)
            self._post_ui(
                lambda w=bound_window, g=is_game: (
                    self._callbacks.on_window_updated(w, g)
                    if self._callbacks and self._is_session_current(gen, sess_id)
                    else None
                )
            )
            self._post_ui(
                lambda: (
                    self._callbacks.on_capture_completed(None, None, "NONE")
                    if self._callbacks and self._is_session_current(gen, sess_id)
                    else None
                )
            )
        except (WindowUnavailableError, WindowIdentityMismatchError) as exc:
            if self._is_session_current(gen, sess_id):
                self._invalidate_connection(str(exc), gen, sess_id)
        except Exception as exc:
            err = str(exc)
            logger.exception("Erro inesperado ao conectar à janela.")
            if self._is_session_current(gen, sess_id):
                with self._session_lock:
                    self._session_generation += 1
                    self._session_id = None
                self._state_manager.transition_to(
                    AppState.ERROR,
                    message="Erro ao conectar à janela selecionada.",
                    error=err,
                )

    def disconnect(self) -> None:
        """Terminate current session, invalidate active capture, and return to DISCONNECTED."""
        with self._session_lock:
            if self._connected_identity is not None:
                logger.info(
                    "Sessão %s encerrada manualmente (HWND=%s).",
                    self._session_id,
                    self._connected_identity.hwnd,
                )
            self._session_generation += 1
            self._session_id = None
            self._connected_identity = None
            self._connected_window = None
            self._connected_is_validated_game = False
            self._last_capture = None

        self._state_manager.transition_to(
            AppState.DISCONNECTED,
            message="Desconectado. Selecione uma janela para continuar.",
        )
        self._post_ui(
            lambda: (
                self._callbacks.on_window_updated(None, False)
                if self._callbacks and not self._closing
                else None
            )
        )
        self._post_ui(
            lambda: (
                self._callbacks.on_capture_completed(None, None, "NONE")
                if self._callbacks and not self._closing
                else None
            )
        )

    def refresh_diagnostics_async(self) -> None:
        """Refresh diagnostic metadata for the active session."""
        with self._session_lock:
            if (
                self._closing
                or self._connected_identity is None
                or self.state != AppState.CONNECTED
            ):
                return
            identity = self._connected_identity
            gen = self._session_generation
            sess_id = self._session_id
        self._executor.submit(self._run_refresh_diagnostics, identity, gen, sess_id)

    def _run_refresh_diagnostics(
        self, identity: WindowIdentity, gen: int, sess_id: str | None
    ) -> None:
        try:
            refreshed = self._window_manager.refresh_window(identity)
            if not self._is_session_current(gen, sess_id):
                return
            is_game = self._window_manager.is_validated_game_window(
                refreshed,
                expected_process_names=self._config.window_detection.expected_process_names,
                expected_titles=self._config.window_detection.expected_titles,
            )
            with self._session_lock:
                if not self._is_session_current(gen, sess_id):
                    return
                self._connected_window = refreshed
                self._connected_is_validated_game = is_game
            self._post_ui(
                lambda w=refreshed, g=is_game: (
                    self._callbacks.on_window_updated(w, g)
                    if self._callbacks and self._is_session_current(gen, sess_id)
                    else None
                )
            )
        except (WindowUnavailableError, WindowIdentityMismatchError) as exc:
            if self._is_session_current(gen, sess_id):
                self._invalidate_connection(str(exc), gen, sess_id)
        except Exception as exc:
            err = str(exc)
            logger.exception("Erro ao atualizar diagnóstico da janela.")
            if self._is_session_current(gen, sess_id):
                self._state_manager.transition_to(
                    AppState.ERROR,
                    message="Erro ao atualizar diagnóstico.",
                    error=err,
                )

    def capture_screen_async(self) -> None:
        """Capture the client area of the connected window for the active session."""
        with self._session_lock:
            if (
                self._closing
                or self._connected_identity is None
                or self.state != AppState.CONNECTED
                or (self._active_capture_future and not self._active_capture_future.done())
            ):
                return
            identity = self._connected_identity
            gen = self._session_generation
            sess_id = self._session_id

        self._state_manager.transition_to(
            AppState.CAPTURING,
            message="Capturando área cliente da janela...",
        )
        self._active_capture_future = self._executor.submit(
            self._run_capture, identity, gen, sess_id
        )

    def capture_live_frame_with_reason(self) -> tuple[object | None, str | None, str]:
        """Validate guard/identity, capture client area via ScreenCaptureService, and return (bgr, error, session_id)."""
        with self._session_lock:
            if self._closing:
                return (None, "Controlador em encerramento.", "")
            if self._connected_identity is None or self.state != AppState.CONNECTED:
                return (None, "Nenhuma janela conectada para captura.", "")
            identity = self._connected_identity
            connected_win = self._connected_window
            gen = self._session_generation
            sess_id = self._session_id or ""

        try:
            self._execution_guard.assert_capture_allowed(
                app_state=self.state,
                window=connected_win,
                expected_identity=identity,
            )
            result = self._capture_service.capture_window(self._window_manager, identity)
            if not self._is_session_current(gen, sess_id):
                return (None, "Captura descartada: sessão alterada durante a captura.", "")
            if result.is_success and result.image_bgr is not None:
                return (result.image_bgr, None, sess_id)
            return (None, result.error_message or "Falha ao capturar área cliente.", sess_id)
        except WindowMinimizedError as exc:
            return (None, str(exc), sess_id)
        except (WindowUnavailableError, WindowIdentityMismatchError) as exc:
            if self._is_session_current(gen, sess_id):
                self._invalidate_connection(str(exc), gen, sess_id)
            return (None, str(exc), sess_id)
        except (SafetyGuardError, CaptureError) as exc:
            return (None, str(exc), sess_id)
        except Exception as exc:
            logger.debug("Captura ao vivo falhou: %s", exc)
            return (None, f"Erro inesperado na captura ao vivo: {exc}", sess_id)

    def capture_live_frame_bgr(self) -> object | None:
        """Capture and return a BGR frame from the currently connected window, or None."""
        bgr, _err, _sid = self.capture_live_frame_with_reason()
        return bgr

    def capture_preview_result(self) -> tuple[CaptureResult | None, str]:
        """Thread-safe capture returning (CaptureResult, error_message) for UI live preview."""
        with self._session_lock:
            if self._closing:
                return (None, "Controlador em encerramento.")
            if self._connected_identity is None or self.state != AppState.CONNECTED:
                return (None, "Jogo desconectado.")
            identity = self._connected_identity
            connected_win = self._connected_window
            gen = self._session_generation
            sess_id = self._session_id or ""

        try:
            self._execution_guard.assert_capture_allowed(
                app_state=self.state,
                window=connected_win,
                expected_identity=identity,
            )
            result = self._capture_service.capture_window(self._window_manager, identity)
            if not self._is_session_current(gen, sess_id):
                return (None, "Sessão alterada durante a captura.")
            if result.is_success and result.image_bgr is not None:
                return (result, "")
            return (None, result.error_message or "Falha ao capturar área cliente.")
        except Exception as exc:
            logger.debug("Prévia operacional falhou na captura: %s", exc)
            return (None, str(exc))

    def _run_capture(self, identity: WindowIdentity, gen: int, sess_id: str | None) -> None:
        try:
            refreshed = self._window_manager.refresh_window(identity)
            if not self._is_session_current(gen, sess_id):
                return

            self._execution_guard.assert_capture_allowed(
                app_state=AppState.CONNECTED,
                window=refreshed,
                expected_identity=identity,
            )

            result = self._capture_service.capture_window(self._window_manager, identity)
            if not self._is_session_current(gen, sess_id):
                return

            with self._session_lock:
                self._connected_window = refreshed
                self._last_capture = result

            logger.info(
                "Captura concluída na sessão %s (%dx%d em %.2f ms).",
                sess_id,
                result.width,
                result.height,
                result.duration_ms,
            )
            self._state_manager.transition_to(
                AppState.CONNECTED,
                message=f"Captura realizada ({result.width}x{result.height}).",
            )
            self._post_ui(
                lambda w=refreshed, g=self._connected_is_validated_game: (
                    self._callbacks.on_window_updated(w, g)
                    if self._callbacks and self._is_session_current(gen, sess_id)
                    else None
                )
            )
            self._post_ui(
                lambda r=result: (
                    self._callbacks.on_capture_completed(r, None, "VALID")
                    if self._callbacks and self._is_session_current(gen, sess_id)
                    else None
                )
            )
        except WindowMinimizedError as exc:
            err_msg = str(exc)
            logger.warning("Captura bloqueada: %s", err_msg)
            if not self._is_session_current(gen, sess_id):
                return
            with contextlib.suppress(Exception):
                self._connected_window = self._window_manager.refresh_window(identity)
            with self._session_lock:
                self._last_capture = None
            self._state_manager.transition_to(AppState.CONNECTED, message=err_msg)
            self._post_ui(
                lambda w=self._connected_window, g=self._connected_is_validated_game: (
                    self._callbacks.on_window_updated(w, g)
                    if self._callbacks and self._is_session_current(gen, sess_id)
                    else None
                )
            )
            self._post_ui(
                lambda m=err_msg: (
                    self._callbacks.on_capture_completed(None, m, "FAILED")
                    if self._callbacks and self._is_session_current(gen, sess_id)
                    else None
                )
            )
        except (WindowUnavailableError, WindowIdentityMismatchError) as exc:
            if self._is_session_current(gen, sess_id):
                self._invalidate_connection(str(exc), gen, sess_id)
        except IsekaiBotError as exc:
            err_msg = str(exc)
            logger.error("Falha na captura: %s", err_msg)
            if not self._is_session_current(gen, sess_id):
                return
            with self._session_lock:
                self._last_capture = None
            self._state_manager.transition_to(AppState.CONNECTED, message=err_msg)
            self._post_ui(
                lambda m=err_msg: (
                    self._callbacks.on_capture_completed(None, m, "FAILED")
                    if self._callbacks and self._is_session_current(gen, sess_id)
                    else None
                )
            )
        except Exception as exc:
            err_msg = str(exc)
            logger.exception("Erro inesperado na captura.")
            if self._is_session_current(gen, sess_id):
                with self._session_lock:
                    self._last_capture = None
                self._state_manager.transition_to(
                    AppState.ERROR,
                    message="Erro inesperado durante a captura.",
                    error=err_msg,
                )
                self._post_ui(
                    lambda m=err_msg: (
                        self._callbacks.on_capture_completed(None, m, "FAILED")
                        if self._callbacks and not self._closing
                        else None
                    )
                )

    def save_last_capture_async(self) -> None:
        """Persist the active capture via CaptureStorageManager after revalidating identity."""
        with self._session_lock:
            capture = self._last_capture
            identity = self._connected_identity
            gen = self._session_generation
            sess_id = self._session_id
        if self._closing or capture is None or not capture.is_success or identity is None:
            return
        self._executor.submit(self._run_save_capture, capture, identity, gen, sess_id)

    def _run_save_capture(
        self,
        capture: CaptureResult,
        identity: WindowIdentity,
        gen: int,
        sess_id: str | None,
    ) -> None:
        try:
            self._window_manager.refresh_window(identity)
            if not self._is_session_current(gen, sess_id):
                return
            entry, cleanup = self._storage_manager.save_capture(capture)
            self._post_ui(
                lambda e=entry, c=cleanup: (
                    self._callbacks.on_capture_saved(e, c)
                    if self._callbacks and not self._closing
                    else None
                )
            )
            self.refresh_storage_async()
        except (WindowUnavailableError, WindowIdentityMismatchError) as exc:
            if self._is_session_current(gen, sess_id):
                self._invalidate_connection(str(exc), gen, sess_id)
        except Exception as exc:
            err_msg = f"Erro ao salvar captura: {exc}"
            logger.warning(err_msg)
            self._post_ui(
                lambda m=err_msg: (
                    self._callbacks.on_capture_completed(None, m, "FAILED")
                    if self._callbacks and not self._closing
                    else None
                )
            )

    def refresh_storage_async(self) -> None:
        """Load storage stats, managed captures, and process RAM in background."""
        if self._closing:
            return
        self._executor.submit(self._run_refresh_storage)

    def _run_refresh_storage(self) -> None:
        try:
            stats = self._storage_manager.get_stats()
            captures = self._storage_manager.list_captures()
            ram_mb = get_process_working_set_mb()
            self._post_ui(
                lambda s=stats, c=captures, r=ram_mb: (
                    self._callbacks.on_storage_updated(s, c, r)
                    if self._callbacks and not self._closing
                    else None
                )
            )
        except Exception as exc:
            err = f"Erro ao ler armazenamento: {exc}"
            logger.warning(err)
            self._post_ui(
                lambda m=err: (
                    self._callbacks.on_storage_message(m, True)
                    if self._callbacks and not self._closing
                    else None
                )
            )

    def update_storage_settings(self, new_settings: StorageSettings) -> None:
        """Persist updated retention limits and refresh storage indicators."""
        self._config.storage = new_settings
        self._config_manager.save(self._config)
        self._storage_manager.update_settings(new_settings)
        self._post_ui(
            lambda: (
                self._callbacks.on_storage_message(
                    "Configurações de armazenamento salvas com sucesso.", False
                )
                if self._callbacks and not self._closing
                else None
            )
        )
        self.refresh_storage_async()

    def change_data_root(self, new_root: Path) -> None:
        """Switch to a validated custom data_root preserving previous directory (Option A)."""
        validation = validate_data_root_path(new_root)
        if not validation.is_valid or validation.resolved_path is None:
            self._post_ui(
                lambda m=validation.reason: (
                    self._callbacks.on_storage_message(m, True)
                    if self._callbacks and not self._closing
                    else None
                )
            )
            return

        new_paths = resolve_app_paths(
            bootstrap_dir=self._paths.bootstrap_dir,
            data_root=validation.resolved_path,
        )
        ensure_directories(new_paths)
        self._paths = new_paths
        self._config.storage.data_root = str(validation.resolved_path)
        self._config_manager.save(self._config)
        self._storage_manager = CaptureStorageManager(new_paths, self._config.storage)
        logger.info("Diretório raiz de dados alterado para: %s", validation.resolved_path)
        self._post_ui(
            lambda p=validation.resolved_path: (
                self._callbacks.on_storage_message(
                    f"Diretório de dados atualizado para {p} (dados anteriores preservados).", False
                )
                if self._callbacks and not self._closing
                else None
            )
        )
        self.refresh_storage_async()

    def apply_retention_async(self) -> None:
        if self._closing:
            return
        self._executor.submit(self._run_apply_retention)

    def _run_apply_retention(self) -> None:
        try:
            res = self._storage_manager.apply_retention()
            self._post_ui(
                lambda m=res.summary: (
                    self._callbacks.on_storage_message(m, False)
                    if self._callbacks and not self._closing
                    else None
                )
            )
            self._run_refresh_storage()
        except Exception as exc:
            self._post_ui(
                lambda m=f"Falha ao aplicar retenção: {exc}": (
                    self._callbacks.on_storage_message(m, True)
                    if self._callbacks and not self._closing
                    else None
                )
            )

    def plan_clear_temporary(self) -> CleanupPlan:
        return self._storage_manager.plan_clear_temporary()

    def clear_temporary_async(self, confirmed_plan: CleanupPlan) -> None:
        if self._closing:
            return
        self._executor.submit(self._run_clear_temporary, confirmed_plan)

    def _run_clear_temporary(self, confirmed_plan: CleanupPlan) -> None:
        try:
            res = self._storage_manager.clear_temporary_captures(confirmed_plan)
            self._post_ui(
                lambda m=res.summary: (
                    self._callbacks.on_storage_message(m, False)
                    if self._callbacks and not self._closing
                    else None
                )
            )
            self._run_refresh_storage()
        except Exception as exc:
            self._post_ui(
                lambda m=f"Falha na limpeza manual: {exc}": (
                    self._callbacks.on_storage_message(m, True)
                    if self._callbacks and not self._closing
                    else None
                )
            )

    def toggle_protection_async(self, capture_id: str, protect: bool) -> None:
        if self._closing:
            return
        self._executor.submit(self._run_toggle_protection, capture_id, protect)

    def _run_toggle_protection(self, capture_id: str, protect: bool) -> None:
        try:
            if protect:
                entry = self._storage_manager.protect_capture(capture_id)
                msg = f"Captura '{entry.filename}' protegida contra limpeza automática."
            else:
                entry = self._storage_manager.unprotect_capture(capture_id)
                msg = f"Proteção removida de '{entry.filename}' (elegível para retenção FIFO)."
            self._post_ui(
                lambda m=msg: (
                    self._callbacks.on_storage_message(m, False)
                    if self._callbacks and not self._closing
                    else None
                )
            )
            self._run_refresh_storage()
        except Exception as exc:
            self._post_ui(
                lambda m=f"Erro ao alterar proteção: {exc}": (
                    self._callbacks.on_storage_message(m, True)
                    if self._callbacks and not self._closing
                    else None
                )
            )

    def export_audit_async(self, run_checks: bool) -> None:
        """Generate and validate an audit ZIP using the shared exporter service."""
        if self._closing or (self._active_export_future and not self._active_export_future.done()):
            return
        self._active_export_future = self._executor.submit(self._run_export_audit, run_checks)

    def _run_export_audit(self, run_checks: bool) -> None:
        try:
            logger.info(
                "Iniciando exportação de pacote de auditoria (run_checks=%s)...", run_checks
            )
            result = export_review_package(
                ExportReviewOptions(
                    release=RELEASE_ID,
                    output_dir=self._paths.review_dir,
                    run_checks=run_checks,
                )
            )
            self._last_audit = result
            logger.info("Pacote de auditoria validado: %s", result.zip_path)
            self._post_ui(
                lambda r=result: (
                    self._callbacks.on_audit_completed(r, None)
                    if self._callbacks and not self._closing
                    else None
                )
            )
        except Exception as exc:
            err = str(exc)
            logger.error("Falha na exportação de auditoria: %s", err)
            self._post_ui(
                lambda m=err: (
                    self._callbacks.on_audit_completed(None, m)
                    if self._callbacks and not self._closing
                    else None
                )
            )

    def _invalidate_connection(self, reason: str, gen: int, sess_id: str | None) -> None:
        with self._session_lock:
            if not self._is_session_current(gen, sess_id):
                return
            self._session_generation += 1
            self._session_id = None
            self._connected_identity = None
            self._connected_window = None
            self._connected_is_validated_game = False
            self._last_capture = None

        self._state_manager.transition_to(
            AppState.WINDOW_UNAVAILABLE,
            message=f"Janela indisponível: {reason}",
            error=reason,
        )
        self._post_ui(
            lambda: (
                self._callbacks.on_window_updated(None, False)
                if self._callbacks and not self._closing
                else None
            )
        )
        self._post_ui(
            lambda: (
                self._callbacks.on_capture_completed(None, None, "OBSOLETE")
                if self._callbacks and not self._closing
                else None
            )
        )

    def persist_window_size(self, width: int, height: int) -> None:
        """Save current window dimensions on clean shutdown."""
        try:
            self._config.ui.window_width = max(960, width)
            self._config.ui.window_height = max(680, height)
            self._config_manager.save(self._config)
        except Exception as exc:
            logger.warning("Não foi possível salvar tamanho da janela: %s", exc)

    def shutdown(self) -> None:
        """Release worker threads cleanly without hanging UI shutdown."""
        with self._session_lock:
            self._closing = True
            self._session_generation += 1
            self._session_id = None
            self._last_capture = None
        self._executor.shutdown(wait=False, cancel_futures=True)
