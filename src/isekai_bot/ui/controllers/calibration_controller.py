"""Controller for the R0.1.0-B.2 visual calibration laboratory with independent references."""

from __future__ import annotations

import logging
import queue
import threading
import uuid
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from isekai_bot.core.state import AppState
from isekai_bot.platform.windows.window_manager import WindowManager
from isekai_bot.platform.windows.window_models import WindowIdentity, WindowInfo
from isekai_bot.safety.execution_guard import ExecutionGuard
from isekai_bot.vision.calibration.calibration_service import (
    CalibrationService,
    compute_image_source_id,
)
from isekai_bot.vision.calibration.geometry import compute_normalized_roi, crop_bgr_region
from isekai_bot.vision.calibration.models import (
    CalibrationProfile,
    CalibrationState,
    CatalogElement,
    ElementReference,
    SamplePolarity,
)
from isekai_bot.vision.calibration.validation import CompatibilityReport
from isekai_bot.vision.capture_storage import CaptureStorageManager, ManagedCaptureEntry
from isekai_bot.vision.screen_capture import ScreenCaptureService

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class CalibrationUiCallbacks:
    """UI hooks invoked on the main thread when calibration state updates."""

    on_profiles_loaded: Callable[[list[CalibrationProfile]], None]
    on_active_profile_changed: Callable[
        [CalibrationProfile | None, CompatibilityReport | None], None
    ]
    on_image_loaded: Callable[[np.ndarray | None, str, bool], None]
    on_references_updated: Callable[[list[ElementReference]], None]
    on_state_changed: Callable[[CalibrationState, str], None]
    on_message: Callable[[str, str], None]  # (message, level: success|info|warning|error)


class CalibrationController:
    """Coordinates calibration state, independent ElementReferences, and stale-task protection."""

    def __init__(
        self,
        service: CalibrationService,
        storage_manager: CaptureStorageManager,
        ui_queue: queue.Queue[Callable[[], None]],
    ) -> None:
        self._service = service
        self._storage_manager = storage_manager
        self._ui_queue = ui_queue
        self._executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="isekai-cal")
        self._callbacks: CalibrationUiCallbacks | None = None

        self._lock = threading.RLock()
        self._generation = 0
        self._image_revision = 0
        self._roi_revision = 0
        self._closing = False
        self._active_capture_future: Future[None] | None = None

        self._state = CalibrationState.NO_PROFILE
        self._active_profile: CalibrationProfile | None = None
        self._active_image_bgr: np.ndarray | None = None
        self._active_image_source: str = "Nenhuma imagem"
        self._active_image_id: str = ""
        self._active_image_kind: str = "none"
        self._active_capture_id: str | None = None
        self._is_historical_image: bool = False
        self._selected_element_id: str | None = None
        self._current_roi: tuple[int, int, int, int] | None = None
        self._has_pending_numeric_edit: bool = False
        self._unsaved_changes: bool = False
        self._include_archived: bool = False

    def bind_callbacks(self, callbacks: CalibrationUiCallbacks) -> None:
        self._callbacks = callbacks

    @property
    def service(self) -> CalibrationService:
        return self._service

    @property
    def state(self) -> CalibrationState:
        return self._state

    @property
    def active_profile(self) -> CalibrationProfile | None:
        return self._active_profile

    @property
    def active_image_bgr(self) -> np.ndarray | None:
        return self._active_image_bgr

    @property
    def active_image_source(self) -> str:
        return self._active_image_source

    @property
    def active_image_id(self) -> str:
        return self._active_image_id

    @property
    def active_capture_id(self) -> str | None:
        return self._active_capture_id

    @property
    def is_historical_image(self) -> bool:
        return self._is_historical_image

    @property
    def selected_element_id(self) -> str | None:
        return self._selected_element_id

    @property
    def current_roi(self) -> tuple[int, int, int, int] | None:
        return self._current_roi

    @property
    def has_pending_numeric_edit(self) -> bool:
        return self._has_pending_numeric_edit

    @property
    def image_revision(self) -> int:
        return self._image_revision

    @property
    def roi_revision(self) -> int:
        return self._roi_revision

    @property
    def unsaved_changes(self) -> bool:
        return self._unsaved_changes

    def set_pending_numeric_edit(self, pending: bool) -> None:
        with self._lock:
            self._has_pending_numeric_edit = pending

    def update_storage_manager(
        self, storage_manager: CaptureStorageManager, service: CalibrationService
    ) -> None:
        with self._lock:
            self._generation += 1
            self._image_revision += 1
            self._roi_revision += 1
            self._storage_manager = storage_manager
            self._service = service
            self._active_profile = None
            self._active_image_bgr = None
            self._active_image_id = ""
            self._current_roi = None
            self._has_pending_numeric_edit = False
            self._unsaved_changes = False
        self.refresh_profiles_async(self._include_archived)

    def _post_ui(self, fn: Callable[[], None]) -> None:
        if not self._closing:
            self._ui_queue.put(fn)

    def _set_state(self, state: CalibrationState, message: str) -> None:
        self._state = state
        self._post_ui(
            lambda s=state, m=message: (
                self._callbacks.on_state_changed(s, m)
                if self._callbacks and not self._closing
                else None
            )
        )

    def _notify(self, msg: str, level: str = "info") -> None:
        self._post_ui(
            lambda m=msg, lvl=level: (
                self._callbacks.on_message(m, lvl)
                if self._callbacks and not self._closing
                else None
            )
        )

    def refresh_profiles_async(self, include_archived: bool | None = None) -> None:
        if self._closing:
            return
        if include_archived is not None:
            self._include_archived = include_archived
        with self._lock:
            gen = self._generation
        self._executor.submit(self._run_refresh_profiles, self._include_archived, gen)

    def _run_refresh_profiles(self, include_archived: bool, gen: int) -> None:
        try:
            profiles = self._service.profiles_repo.list_profiles(include_archived=include_archived)
            if self._closing or self._generation != gen:
                return
            self._post_ui(
                lambda p=profiles: (
                    self._callbacks.on_profiles_loaded(p)
                    if self._callbacks and not self._closing
                    else None
                )
            )
        except Exception as exc:
            self._notify(f"Erro ao listar perfis: {exc}", "error")

    def create_profile(
        self, name: str, description: str, window: WindowInfo | None
    ) -> CalibrationProfile:
        profile = self._service.create_profile(name=name, description=description, window=window)
        self.set_active_profile(profile, window)
        self.refresh_profiles_async()
        self._notify(f"Perfil '{profile.name}' criado.", "success")
        return profile

    def rename_active_profile(
        self, new_name: str, window: WindowInfo | None
    ) -> CalibrationProfile | None:
        if self._active_profile is None:
            return None
        renamed = self._service.rename_profile(self._active_profile.profile_id, new_name)
        self.set_active_profile(renamed, window)
        self.refresh_profiles_async()
        self._notify(f"Perfil renomeado para '{renamed.name}'.", "success")
        return renamed

    def duplicate_active_profile(
        self, new_name: str, window: WindowInfo | None
    ) -> CalibrationProfile | None:
        if self._active_profile is None:
            return None
        dup = self._service.duplicate_profile(self._active_profile.profile_id, new_name)
        self.set_active_profile(dup, window)
        self.refresh_profiles_async()
        self._notify(f"Perfil duplicado para '{dup.name}'.", "success")
        return dup

    def set_active_profile_archived(self, archived: bool, window: WindowInfo | None) -> None:
        if self._active_profile is None:
            return
        updated = self._service.set_profile_archived(self._active_profile.profile_id, archived)
        if archived and not self._include_archived:
            self.set_active_profile(None, window)
        else:
            self.set_active_profile(updated, window)
        self.refresh_profiles_async()
        self._notify("Perfil arquivado." if archived else "Perfil restaurado.", "info")

    def delete_active_profile(self) -> int:
        if self._active_profile is None:
            return 0
        pid = self._active_profile.profile_id
        pname = self._active_profile.name
        removed_tpls = self._service.delete_profile_and_templates(pid)
        self.set_active_profile(None, None)
        self.refresh_profiles_async()
        self._notify(f"Perfil '{pname}' excluído ({removed_tpls} amostra(s) removida(s)).", "info")
        return removed_tpls

    def set_active_profile(
        self, profile: CalibrationProfile | None, window: WindowInfo | None
    ) -> None:
        if profile is not None:
            profile = self._service.load_and_reconcile_profile(profile.profile_id)
        with self._lock:
            self._generation += 1
            self._roi_revision += 1
            self._active_profile = profile
            self._unsaved_changes = False
            self._has_pending_numeric_edit = False
            self._restore_roi_for_current_context_unlocked()

        if profile is None:
            self._set_state(CalibrationState.NO_PROFILE, "Nenhum perfil ativo.")
            self._post_ui(
                lambda: (
                    self._callbacks.on_active_profile_changed(None, None)
                    if self._callbacks and not self._closing
                    else None
                )
            )
            self._emit_references()
            return

        for ce in profile.custom_elements:
            self._service.catalog.register_custom(ce)
        report = self._service.check_compatibility(profile, window)
        self._set_state(CalibrationState.PROFILE_LOADED, f"Perfil ativo: {profile.name}")
        self._post_ui(
            lambda p=profile, r=report: (
                self._callbacks.on_active_profile_changed(p, r)
                if self._callbacks and not self._closing
                else None
            )
        )
        self._emit_references()

    def refresh_compatibility(self, window: WindowInfo | None) -> None:
        """Re-evaluate active profile compatibility against the latest window/session state."""
        with self._lock:
            profile = self._active_profile
            gen = self._generation
        if profile is None or self._closing:
            return
        report = self._service.check_compatibility(profile, window)
        self._post_ui(
            lambda p=profile, r=report, g=gen: (
                self._callbacks.on_active_profile_changed(p, r)
                if self._callbacks and not self._closing and self._generation == g
                else None
            )
        )

    def _restore_roi_for_current_context_unlocked(self) -> None:
        """Restore matching reference ROI for current image, or operational ROI if compatible."""
        if self._active_profile is None or not self._selected_element_id:
            self._current_roi = None
            return

        # First check if there is an independent reference saved for THIS exact image
        if self._active_image_id:
            for ref in self._active_profile.references.values():
                if (
                    ref.element_id == self._selected_element_id
                    and ref.source_image_id == self._active_image_id
                    and not ref.needs_review
                    and self._active_image_bgr is not None
                ):
                    ih, iw = self._active_image_bgr.shape[:2]
                    if ref.x + ref.width <= iw and ref.y + ref.height <= ih:
                        self._current_roi = (ref.x, ref.y, ref.width, ref.height)
                        return

        # Do not silently force last ROI onto a different image if dimensions differ
        op_roi = self._active_profile.elements.get(self._selected_element_id)
        if op_roi is not None and self._active_image_bgr is not None:
            ih, iw = self._active_image_bgr.shape[:2]
            if (
                op_roi.reference_width == iw
                and op_roi.reference_height == ih
                and op_roi.x + op_roi.width <= iw
                and op_roi.y + op_roi.height <= ih
            ):
                self._current_roi = (op_roi.x, op_roi.y, op_roi.width, op_roi.height)
                return

        self._current_roi = None

    def _apply_loaded_image(
        self,
        image_bgr: np.ndarray,
        label: str,
        capture_id: str | None,
        is_historical: bool,
        source_kind: str,
    ) -> None:
        contiguous = np.ascontiguousarray(image_bgr)
        img_id = compute_image_source_id(contiguous, capture_id)
        with self._lock:
            self._image_revision += 1
            self._roi_revision += 1
            self._active_image_bgr = contiguous
            self._active_image_source = label
            self._active_image_id = img_id
            self._active_image_kind = source_kind
            self._active_capture_id = capture_id
            self._is_historical_image = is_historical
            self._unsaved_changes = False
            self._has_pending_numeric_edit = False
            self._restore_roi_for_current_context_unlocked()

        self._set_state(CalibrationState.IMAGE_LOADED, f"Imagem carregada: {label}")
        self._post_ui(
            lambda img=contiguous, lbl=label, hist=is_historical: (
                self._callbacks.on_image_loaded(img, lbl, hist)
                if self._callbacks and not self._closing
                else None
            )
        )
        self._emit_references()

    def load_live_capture(self, image_bgr: np.ndarray, label: str) -> None:
        self._apply_loaded_image(
            image_bgr, label, capture_id=None, is_historical=False, source_kind="live"
        )

    def capture_from_game_async(
        self,
        window_manager: WindowManager,
        expected_identity: WindowIdentity | None,
        capture_service: ScreenCaptureService,
        execution_guard: ExecutionGuard,
        app_state: AppState,
    ) -> None:
        if self._closing:
            return
        if expected_identity is None or app_state != AppState.CONNECTED:
            self._notify(
                "Conecte-se à janela do jogo na aba Diagnóstico antes de capturar.", "warning"
            )
            return
        with self._lock:
            if self._active_capture_future and not self._active_capture_future.done():
                return
            op_token = uuid.uuid4().hex
            gen = self._generation
            sess_id = expected_identity.session_id
        self._active_capture_future = self._executor.submit(
            self._run_capture_from_game,
            window_manager,
            expected_identity,
            capture_service,
            execution_guard,
            gen,
            sess_id,
            op_token,
        )

    def _run_capture_from_game(
        self,
        window_manager: WindowManager,
        expected_identity: WindowIdentity,
        capture_service: ScreenCaptureService,
        execution_guard: ExecutionGuard,
        gen: int,
        sess_id: str | None,
        _op_token: str,
    ) -> None:
        try:
            refreshed = window_manager.refresh_window(expected_identity)
            if refreshed.identity.session_id != sess_id:
                return
            execution_guard.assert_capture_allowed(AppState.CONNECTED, refreshed, expected_identity)
            result = capture_service.capture_window(window_manager, expected_identity)
            with self._lock:
                if self._closing or self._generation != gen:
                    return
            if not result.is_success or result.image_bgr is None:
                self._notify(result.error_message or "Falha na captura.", "error")
                return
            lbl = (
                f"Ao vivo ({result.width}x{result.height} @ "
                f"{result.timestamp.strftime('%H:%M:%S')})"
            )
            self._apply_loaded_image(
                result.image_bgr, lbl, capture_id=None, is_historical=False, source_kind="live"
            )
            self._notify(f"Captura carregada ({result.width}x{result.height}).", "success")
        except Exception as exc:
            self._notify(f"Captura indisponível: {exc}", "error")

    def load_historical_capture_async(self, entry: ManagedCaptureEntry) -> None:
        with self._lock:
            gen = self._generation
            img_rev = self._image_revision
        self._executor.submit(self._run_load_historical, entry, gen, img_rev)

    def _run_load_historical(
        self, entry: ManagedCaptureEntry, gen: int, expected_img_rev: int
    ) -> None:
        try:
            folder = (
                self._storage_manager.paths.protected_dir
                if entry.protected
                else self._storage_manager.paths.captures_dir
            )
            img_path = folder / entry.filename
            bgr = self._service.load_reference_image(img_path)
            with self._lock:
                if (
                    self._closing
                    or self._generation != gen
                    or self._image_revision != expected_img_rev
                ):
                    return
            lbl = f"Histórica ({entry.filename} @ {entry.created_at})"
            self._apply_loaded_image(
                bgr, lbl, capture_id=entry.capture_id, is_historical=True, source_kind="historical"
            )
        except Exception as exc:
            self._notify(f"Erro ao abrir captura histórica: {exc}", "error")

    def import_external_image_async(self, path: Path) -> None:
        with self._lock:
            gen = self._generation
            img_rev = self._image_revision
        self._executor.submit(self._run_import_image, path, gen, img_rev)

    def _run_import_image(self, path: Path, gen: int, expected_img_rev: int) -> None:
        try:
            bgr = self._service.load_reference_image(path)
            with self._lock:
                if (
                    self._closing
                    or self._generation != gen
                    or self._image_revision != expected_img_rev
                ):
                    return
            self._apply_loaded_image(
                bgr,
                f"Importada ({path.name})",
                capture_id=None,
                is_historical=True,
                source_kind="imported",
            )
        except Exception as exc:
            self._notify(f"Erro ao importar imagem: {exc}", "error")

    def select_element(self, element_id: str | None) -> None:
        with self._lock:
            self._selected_element_id = element_id
            self._roi_revision += 1
            self._unsaved_changes = False
            self._has_pending_numeric_edit = False
            self._restore_roi_for_current_context_unlocked()
        self._emit_references()

    def set_current_roi(self, roi: tuple[int, int, int, int] | None) -> tuple[bool, str]:
        """Validate and update canonical ROI state; invalidates saving on invalid coordinates."""
        with self._lock:
            self._roi_revision += 1
            if roi is None:
                self._current_roi = None
                self._unsaved_changes = False
                self._has_pending_numeric_edit = False
                self._set_state(CalibrationState.IMAGE_LOADED, "Seleção limpa.")
                return (True, "Nenhuma região selecionada.")

            if self._active_image_bgr is None:
                self._current_roi = None
                self._set_state(CalibrationState.NO_IMAGE, "Nenhuma imagem carregada.")
                return (False, "Nenhuma imagem carregada.")

            h, w = self._active_image_bgr.shape[:2]
            try:
                compute_normalized_roi(*roi, w, h)
            except ValueError as exc:
                self._current_roi = None
                self._set_state(CalibrationState.ROI_INVALID, str(exc))
                return (False, str(exc))

            self._current_roi = roi
            self._has_pending_numeric_edit = False
            self._unsaved_changes = True
            self._set_state(CalibrationState.ROI_VALID, "Prévia atualizada.")
            return (True, "Prévia atualizada.")

    def get_preview_crop_bgr(self) -> np.ndarray | None:
        with self._lock:
            if self._active_image_bgr is None or self._current_roi is None:
                return None
            try:
                return crop_bgr_region(self._active_image_bgr, *self._current_roi)
            except Exception:
                return None

    def _validate_ready_to_save_unlocked(self) -> tuple[bool, str]:
        if self._active_profile is None or not self._selected_element_id:
            return (False, "Selecione um perfil e um elemento do catálogo.")
        if self._active_image_bgr is None:
            return (False, "Nenhuma imagem carregada.")
        if self._has_pending_numeric_edit:
            return (False, "Existem alterações numéricas pendentes ou inválidas.")
        if self._current_roi is None:
            return (False, "Selecione uma ROI válida antes de salvar.")
        h, w = self._active_image_bgr.shape[:2]
        try:
            compute_normalized_roi(*self._current_roi, w, h)
        except ValueError as exc:
            return (False, str(exc))
        return (True, "OK")

    def save_current_roi(self) -> bool:
        with self._lock:
            ok, msg = self._validate_ready_to_save_unlocked()
            if not ok:
                self._notify(msg, "warning")
                return False
            assert self._active_profile is not None
            assert self._selected_element_id is not None
            assert self._active_image_bgr is not None
            assert self._current_roi is not None
            h, w = self._active_image_bgr.shape[:2]
            self._service.save_roi(
                profile=self._active_profile,
                element_id=self._selected_element_id,
                x=self._current_roi[0],
                y=self._current_roi[1],
                width=self._current_roi[2],
                height=self._current_roi[3],
                ref_width=w,
                ref_height=h,
                source_capture_id=self._active_capture_id,
            )
            self._unsaved_changes = False
        self._notify(f"ROI operacional salva para '{self._selected_element_id}'.", "success")
        return True

    def save_new_reference_async(
        self,
        notes: str,
        polarity: SamplePolarity,
        on_completed: Callable[[bool, str], None] | None = None,
    ) -> None:
        with self._lock:
            ok, msg = self._validate_ready_to_save_unlocked()
            if not ok or self._closing:
                self._notify(msg, "warning")
                if callable(on_completed):
                    self._post_ui(lambda m=msg: on_completed(False, m))
                return
            assert self._active_profile is not None
            assert self._selected_element_id is not None
            assert self._active_image_bgr is not None
            assert self._current_roi is not None
            gen = self._generation
            img_rev = self._image_revision
            roi_rev = self._roi_revision
            prof = self._active_profile
            eid = self._selected_element_id
            img_copy = self._active_image_bgr.copy()
            roi_val = self._current_roi
            img_id = self._active_image_id
            src_kind = self._active_image_kind
            src_lbl = self._active_image_source

        self._set_state(CalibrationState.SAVING, "Salvando nova amostra PNG...")
        self._executor.submit(
            self._run_save_new_reference,
            prof,
            eid,
            img_copy,
            roi_val,
            img_id,
            src_kind,
            src_lbl,
            notes,
            polarity,
            gen,
            img_rev,
            roi_rev,
            on_completed,
        )

    def _run_save_new_reference(
        self,
        profile: CalibrationProfile,
        element_id: str,
        image_bgr: np.ndarray,
        roi: tuple[int, int, int, int],
        img_id: str,
        src_kind: str,
        src_lbl: str,
        notes: str,
        polarity: SamplePolarity,
        gen: int,
        img_rev: int,
        roi_rev: int,
        on_completed: Callable[[bool, str], None] | None = None,
    ) -> None:
        try:
            with self._lock:
                if (
                    self._closing
                    or self._generation != gen
                    or self._image_revision != img_rev
                    or self._roi_revision != roi_rev
                ):
                    if callable(on_completed) and not self._closing:
                        self._post_ui(
                            lambda: on_completed(
                                False,
                                "Salvamento cancelado: a seleção ou imagem foi alterada.",
                            )
                        )
                    return
            ref = self._service.save_new_reference(
                profile=profile,
                element_id=element_id,
                image_bgr=image_bgr,
                x=roi[0],
                y=roi[1],
                width=roi[2],
                height=roi[3],
                source_image_id=img_id,
                source_kind=src_kind,
                source_label=src_lbl,
                notes=notes,
                polarity=polarity,
            )
            with self._lock:
                if (
                    self._closing
                    or self._generation != gen
                    or self._image_revision != img_rev
                    or self._roi_revision != roi_rev
                ):
                    if callable(on_completed) and not self._closing:
                        self._post_ui(
                            lambda: on_completed(
                                False,
                                "Salvamento descartado: a seleção foi alterada durante a gravação.",
                            )
                        )
                    return
                self._unsaved_changes = False
            ok_msg = f"Nova amostra salva ({ref.width}x{ref.height}): {ref.friendly_name}"
            self._set_state(CalibrationState.PROFILE_LOADED, f"Amostra salva: {ref.friendly_name}")
            self._notify(ok_msg, "success")
            self._emit_references()
            if callable(on_completed):
                self._post_ui(lambda m=ok_msg: on_completed(True, m))
        except Exception as exc:
            err_msg = f"Falha ao salvar amostra: {exc}"
            self._set_state(CalibrationState.ERROR, f"Erro ao salvar amostra: {exc}")
            self._notify(err_msg, "error")
            if callable(on_completed):
                self._post_ui(lambda m=err_msg: on_completed(False, m))

    def update_reference(
        self,
        reference_id: str,
        notes: str | None = None,
        polarity: SamplePolarity | None = None,
        use_current_roi: bool = False,
    ) -> ElementReference | None:
        with self._lock:
            if self._active_profile is None:
                return None
            if use_current_roi:
                ok, msg = self._validate_ready_to_save_unlocked()
                if not ok:
                    self._notify(msg, "warning")
                    return None
                assert self._active_image_bgr is not None
                assert self._current_roi is not None
                updated = self._service.update_existing_reference(
                    self._active_profile,
                    reference_id,
                    image_bgr=self._active_image_bgr,
                    x=self._current_roi[0],
                    y=self._current_roi[1],
                    width=self._current_roi[2],
                    height=self._current_roi[3],
                    source_image_id=self._active_image_id,
                    source_kind=self._active_image_kind,
                    source_label=self._active_image_source,
                    notes=notes,
                    polarity=polarity,
                )
                self._unsaved_changes = False
            else:
                updated = self._service.update_existing_reference(
                    self._active_profile,
                    reference_id,
                    notes=notes,
                    polarity=polarity,
                )
        self._notify(f"Amostra atualizada: {updated.friendly_name}", "success")
        self._emit_references()
        return updated

    def toggle_reference_enabled(self, reference_id: str) -> None:
        if self._active_profile is None:
            return
        ref = self._active_profile.references.get(reference_id)
        if ref is None:
            return
        self._service.update_existing_reference(
            self._active_profile, reference_id, enabled=not ref.enabled
        )
        self._emit_references()

    def delete_reference(self, reference_id: str) -> None:
        if self._active_profile is None:
            return
        self._service.delete_reference(self._active_profile, reference_id)
        self._notify("Amostra excluída.", "info")
        self._emit_references()

    def _emit_references(self) -> None:
        if self._closing:
            return
        with self._lock:
            prof = self._active_profile
            eid = self._selected_element_id
        refs = self._service.list_references(prof, element_id=eid) if prof else []
        self._post_ui(
            lambda items=refs: (
                self._callbacks.on_references_updated(items)
                if self._callbacks and not self._closing
                else None
            )
        )

    def add_custom_element(
        self, element_id: str, context: str, display_name_pt: str
    ) -> CatalogElement | None:
        if self._active_profile is None:
            self._notify("Crie ou selecione um perfil antes de adicionar elemento.", "warning")
            return None
        elem = self._service.register_custom_element(
            self._active_profile,
            element_id=element_id,
            context=context,
            display_name_pt=display_name_pt,
        )
        self._notify(f"Elemento '{elem.element_id}' adicionado ao catálogo.", "success")
        return elem

    def shutdown(self) -> None:
        with self._lock:
            self._closing = True
            self._generation += 1
            self._image_revision += 1
            self._roi_revision += 1
            self._active_image_bgr = None
        self._executor.shutdown(wait=False, cancel_futures=True)
