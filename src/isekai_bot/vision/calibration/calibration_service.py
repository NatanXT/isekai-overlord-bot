"""Application service for visual calibration profiles, independent references, and safe ZIP I/O."""

from __future__ import annotations

import contextlib
import hashlib
import json
import logging
import os
import tempfile
import uuid
import zipfile
from collections.abc import Callable
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from isekai_bot.core.exceptions import CaptureError, StorageError, StoragePathUnsafeError
from isekai_bot.core.paths import AppPaths, is_reparse_or_symlink
from isekai_bot.platform.windows.window_models import WindowInfo
from isekai_bot.vision.calibration.catalog import ElementCatalog
from isekai_bot.vision.calibration.geometry import compute_normalized_roi, crop_bgr_region
from isekai_bot.vision.calibration.models import (
    CALIBRATION_PROFILE_SCHEMA_VERSION,
    CalibrationProfile,
    CatalogElement,
    ElementReference,
    ElementStatus,
    RegionOfInterest,
    SamplePolarity,
    VisualTemplate,
)
from isekai_bot.vision.calibration.profile_repository import ProfileRepository, validate_safe_id
from isekai_bot.vision.calibration.template_repository import TemplateRepository
from isekai_bot.vision.calibration.validation import (
    CompatibilityReport,
    compute_aspect_ratio,
    validate_profile_compatibility,
)

logger = logging.getLogger(__name__)

ALLOWED_IMAGE_EXTENSIONS: frozenset[str] = frozenset({".png", ".jpg", ".jpeg", ".bmp", ".webp"})
MAX_IMPORT_IMAGE_BYTES = 50 * 1024 * 1024
MAX_IMPORT_IMAGE_DIM = 8192
MAX_PROFILE_PACKAGE_BYTES = 100 * 1024 * 1024
MAX_PROFILE_PACKAGE_ENTRY_BYTES = 25 * 1024 * 1024
MAX_PROFILE_PACKAGE_FILES = 500
MAX_ZIP_COMPRESSION_RATIO = 100.0


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def compute_image_source_id(image_bgr: np.ndarray, capture_id: str | None = None) -> str:
    """Compute a canonical content-based identifier for an image independent of origin/filename."""
    _ = capture_id  # Kept for signature compatibility; canonical identity depends solely on pixels + dimensions.
    h = hashlib.sha256()
    h.update(f"{image_bgr.shape[1]}x{image_bgr.shape[0]}:".encode("ascii"))
    h.update(np.ascontiguousarray(image_bgr).tobytes())
    digest = h.hexdigest()[:16]
    return f"img_{digest}"


class CalibrationService:
    """Coordinates calibration profiles, independent ElementReferences, templates, and ZIP I/O."""

    def __init__(self, paths: AppPaths) -> None:
        self._paths = paths
        self._profiles = ProfileRepository(paths.calibration_profiles_dir)
        self._templates = TemplateRepository(paths.calibration_templates_dir)
        self._catalog = ElementCatalog()
        self._template_invalidation_listeners: list[Callable[[str], None]] = []

    def register_template_invalidation_listener(self, listener: Callable[[str], None]) -> None:
        """Register a callback notified whenever a template is modified, disabled, or deleted."""
        if listener not in self._template_invalidation_listeners:
            self._template_invalidation_listeners.append(listener)

    def _notify_template_invalidated(self, template_id: str) -> None:
        if not template_id:
            return
        for listener in list(self._template_invalidation_listeners):
            with contextlib.suppress(Exception):
                listener(template_id)

    @property
    def catalog(self) -> ElementCatalog:
        return self._catalog

    @property
    def profiles_repo(self) -> ProfileRepository:
        return self._profiles

    @property
    def templates_repo(self) -> TemplateRepository:
        return self._templates

    def create_profile(
        self,
        name: str,
        description: str = "",
        window: WindowInfo | None = None,
        client_width: int = 0,
        client_height: int = 0,
    ) -> CalibrationProfile:
        cleaned_name = name.strip()
        if not cleaned_name:
            raise ValueError("Nome do perfil não pode ser vazio.")

        w = window.geometry.client_width if window else client_width
        h = window.geometry.client_height if window else client_height
        dpi = window.monitor.dpi_x if (window and window.monitor) else None
        scale = window.monitor.scale_percent if (window and window.monitor) else None
        proc = (
            window.identity.process_name
            if (window and window.identity.process_name)
            else "IsekaiWaifuOverlord.exe"
        )
        title = window.title if (window and window.title) else "IsekaiWaifuOverlord"
        now = datetime.now().isoformat(timespec="seconds")

        profile = CalibrationProfile(
            profile_id=f"prof_{uuid.uuid4().hex[:10]}",
            name=cleaned_name,
            description=description.strip(),
            schema_version=CALIBRATION_PROFILE_SCHEMA_VERSION,
            game_process_name=proc,
            game_window_title=title,
            client_width=max(0, w),
            client_height=max(0, h),
            aspect_ratio=compute_aspect_ratio(w, h),
            dpi=dpi,
            display_scale=scale,
            language="pt-BR",
            created_at=now,
            updated_at=now,
            calibration_status=ElementStatus.PENDING,
            archived=False,
        )
        self._profiles.save(profile)
        return profile

    def duplicate_profile(self, source_profile_id: str, new_name: str) -> CalibrationProfile:
        source = self.load_and_reconcile_profile(source_profile_id)
        now = datetime.now().isoformat(timespec="seconds")
        new_id = f"prof_{uuid.uuid4().hex[:10]}"

        cloned_elements: dict[str, RegionOfInterest] = {}
        for eid, roi in source.elements.items():
            cloned_elements[eid] = RegionOfInterest(
                roi_id=f"roi_{uuid.uuid4().hex[:10]}",
                element_id=roi.element_id,
                profile_id=new_id,
                x=roi.x,
                y=roi.y,
                width=roi.width,
                height=roi.height,
                normalized_x=roi.normalized_x,
                normalized_y=roi.normalized_y,
                normalized_width=roi.normalized_width,
                normalized_height=roi.normalized_height,
                reference_width=roi.reference_width,
                reference_height=roi.reference_height,
                source_capture_id=roi.source_capture_id,
                created_at=now,
                updated_at=now,
            )

        cloned_refs: dict[str, ElementReference] = {}
        for ref in source.references.values():
            new_ref_id = f"ref_{uuid.uuid4().hex[:10]}"
            new_roi_id = f"roi_{uuid.uuid4().hex[:10]}"
            new_tpl_id = f"tpl_{uuid.uuid4().hex[:10]}"
            src_png = self._templates.templates_dir / ref.template_rel_path
            new_rel_path = ref.template_rel_path
            if src_png.exists() and not is_reparse_or_symlink(src_png):
                arr = np.frombuffer(src_png.read_bytes(), dtype=np.uint8)
                bgr = cv2.imdecode(arr, cv2.IMREAD_COLOR)
                if bgr is not None:
                    fname = f"{ref.element_id}_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{new_tpl_id[-4:]}.png"
                    saved_tpl = self._templates.save_crop_png(
                        bgr,
                        VisualTemplate(
                            template_id=new_tpl_id,
                            element_id=ref.element_id,
                            profile_id=new_id,
                            roi_id=new_roi_id,
                            filename=fname,
                            rel_path=f"{new_id}/{ref.element_id}/{fname}",
                            width=int(bgr.shape[1]),
                            height=int(bgr.shape[0]),
                            sha256="",
                            created_at=now,
                            source_capture_id=ref.source_image_id,
                            notes=ref.notes,
                            polarity=ref.polarity,
                            enabled=ref.enabled,
                        ),
                    )
                    new_rel_path = saved_tpl.rel_path

            cloned_refs[new_ref_id] = ElementReference(
                reference_id=new_ref_id,
                profile_id=new_id,
                element_id=ref.element_id,
                friendly_name=ref.friendly_name,
                template_id=new_tpl_id,
                roi_id=new_roi_id,
                x=ref.x,
                y=ref.y,
                width=ref.width,
                height=ref.height,
                normalized_x=ref.normalized_x,
                normalized_y=ref.normalized_y,
                normalized_width=ref.normalized_width,
                normalized_height=ref.normalized_height,
                reference_width=ref.reference_width,
                reference_height=ref.reference_height,
                source_image_id=ref.source_image_id,
                source_kind=ref.source_kind,
                source_label=ref.source_label,
                template_rel_path=new_rel_path,
                template_sha256=ref.template_sha256,
                polarity=ref.polarity,
                enabled=ref.enabled,
                notes=ref.notes,
                dpi=ref.dpi,
                display_scale=ref.display_scale,
                needs_review=ref.needs_review,
                schema_version=CALIBRATION_PROFILE_SCHEMA_VERSION,
                created_at=now,
                updated_at=now,
            )

        cloned = CalibrationProfile(
            profile_id=new_id,
            name=new_name.strip() or f"{source.name} (Cópia)",
            description=source.description,
            schema_version=CALIBRATION_PROFILE_SCHEMA_VERSION,
            game_process_name=source.game_process_name,
            game_window_title=source.game_window_title,
            client_width=source.client_width,
            client_height=source.client_height,
            aspect_ratio=source.aspect_ratio,
            dpi=source.dpi,
            display_scale=source.display_scale,
            language=source.language,
            created_at=now,
            updated_at=now,
            calibration_status=source.calibration_status,
            archived=False,
            elements=cloned_elements,
            references=cloned_refs,
            custom_elements=list(source.custom_elements),
        )
        self._profiles.save(cloned)
        return cloned

    def load_and_reconcile_profile(self, profile_id: str) -> CalibrationProfile:
        """Load profile and idempotently migrate any unlinked legacy v1 templates into ElementReferences."""
        profile = self._profiles.load(profile_id)
        existing_tpl_ids = {ref.template_id for ref in profile.references.values()}
        legacy_tpls = self._templates.list_templates(profile_id=profile.profile_id)
        changed = False

        # Group legacy templates by element_id to detect ambiguous v1 overwrites
        by_elem: dict[str, list[VisualTemplate]] = {}
        for tpl in legacy_tpls:
            if tpl.template_id not in existing_tpl_ids:
                by_elem.setdefault(tpl.element_id, []).append(tpl)

        for eid, tpls in by_elem.items():
            op_roi = profile.elements.get(eid)
            for idx, tpl in enumerate(tpls, start=1):
                can_recover_roi = (
                    len(tpls) == 1
                    and op_roi is not None
                    and op_roi.roi_id == tpl.roi_id
                    and op_roi.width == tpl.width
                    and op_roi.height == tpl.height
                )
                ref_id = f"ref_{uuid.uuid4().hex[:10]}"
                if can_recover_roi and op_roi is not None:
                    x, y, w, h = op_roi.x, op_roi.y, op_roi.width, op_roi.height
                    nx, ny, nw, nh = (
                        op_roi.normalized_x,
                        op_roi.normalized_y,
                        op_roi.normalized_width,
                        op_roi.normalized_height,
                    )
                    rw, rh = op_roi.reference_width, op_roi.reference_height
                    needs_review = False
                else:
                    # Do NOT invent coordinates for ambiguous legacy v1 templates!
                    x, y, w, h = 0, 0, tpl.width, tpl.height
                    rw = profile.client_width or tpl.width
                    rh = profile.client_height or tpl.height
                    nx = 0.0
                    ny = 0.0
                    nw = round(w / max(1, rw), 6)
                    nh = round(h / max(1, rh), 6)
                    needs_review = True

                elem = self._catalog.get(eid)
                base_name = elem.display_name_pt if elem else eid
                profile.references[ref_id] = ElementReference(
                    reference_id=ref_id,
                    profile_id=profile.profile_id,
                    element_id=eid,
                    friendly_name=f"{base_name} — Amostra {idx:02d}",
                    template_id=tpl.template_id,
                    roi_id=tpl.roi_id,
                    x=x,
                    y=y,
                    width=w,
                    height=h,
                    normalized_x=nx,
                    normalized_y=ny,
                    normalized_width=nw,
                    normalized_height=nh,
                    reference_width=rw,
                    reference_height=rh,
                    source_image_id=tpl.source_capture_id or "legacy",
                    source_kind="legacy",
                    source_label="Migrada de v1",
                    template_rel_path=tpl.rel_path,
                    template_sha256=tpl.sha256,
                    polarity=tpl.polarity,
                    enabled=tpl.enabled,
                    notes=tpl.notes,
                    dpi=profile.dpi,
                    display_scale=profile.display_scale,
                    needs_review=needs_review,
                    schema_version=CALIBRATION_PROFILE_SCHEMA_VERSION,
                    created_at=tpl.created_at,
                    updated_at=tpl.created_at,
                )
                changed = True

        if changed:
            self._profiles.save(profile)
        return profile

    def save_roi(
        self,
        profile: CalibrationProfile,
        element_id: str,
        x: int,
        y: int,
        width: int,
        height: int,
        ref_width: int,
        ref_height: int,
        source_capture_id: str | None = None,
    ) -> RegionOfInterest:
        """Save the operational search region for element_id without altering independent references."""
        nx, ny, nw, nh = compute_normalized_roi(x, y, width, height, ref_width, ref_height)
        now = datetime.now().isoformat(timespec="seconds")

        existing = profile.elements.get(element_id)
        roi = RegionOfInterest(
            roi_id=existing.roi_id if existing else f"roi_{uuid.uuid4().hex[:10]}",
            element_id=element_id,
            profile_id=profile.profile_id,
            x=x,
            y=y,
            width=width,
            height=height,
            normalized_x=nx,
            normalized_y=ny,
            normalized_width=nw,
            normalized_height=nh,
            reference_width=ref_width,
            reference_height=ref_height,
            source_capture_id=source_capture_id,
            created_at=existing.created_at if existing else now,
            updated_at=now,
        )
        if profile.client_width <= 0 or profile.client_height <= 0:
            profile.client_width = ref_width
            profile.client_height = ref_height
            profile.aspect_ratio = compute_aspect_ratio(ref_width, ref_height)

        profile.elements[element_id] = roi
        profile.calibration_status = ElementStatus.CALIBRATED
        self._profiles.save(profile)
        return roi

    def save_new_reference(
        self,
        profile: CalibrationProfile,
        element_id: str,
        image_bgr: np.ndarray,
        x: int,
        y: int,
        width: int,
        height: int,
        source_image_id: str,
        source_kind: str = "live",
        source_label: str = "",
        notes: str = "",
        polarity: SamplePolarity = SamplePolarity.POSITIVE,
        dpi: int | None = None,
        display_scale: int | None = None,
    ) -> ElementReference:
        """Create a brand-new independent ElementReference + PNG without touching existing ones."""
        ref_h, ref_w = image_bgr.shape[:2]
        nx, ny, nw, nh = compute_normalized_roi(x, y, width, height, ref_w, ref_h)
        crop_bgr = crop_bgr_region(image_bgr, x, y, width, height)

        now = datetime.now().isoformat(timespec="seconds")
        safe_elem = validate_safe_id(element_id, "element_id")
        ref_id = f"ref_{uuid.uuid4().hex[:10]}"
        roi_id = f"roi_{uuid.uuid4().hex[:10]}"
        tpl_id = f"tpl_{uuid.uuid4().hex[:10]}"
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = f"{safe_elem}_{stamp}_{tpl_id[-4:]}.png"

        template = VisualTemplate(
            template_id=tpl_id,
            element_id=safe_elem,
            profile_id=profile.profile_id,
            roi_id=roi_id,
            filename=filename,
            rel_path=f"{profile.profile_id}/{safe_elem}/{filename}",
            width=width,
            height=height,
            sha256="",
            created_at=now,
            source_capture_id=source_image_id,
            notes=notes.strip(),
            status=ElementStatus.CALIBRATED,
            polarity=polarity,
            enabled=True,
        )
        saved_tpl = self._templates.save_crop_png(crop_bgr, template)

        existing_count = sum(1 for r in profile.references.values() if r.element_id == safe_elem)
        elem = self._catalog.get(safe_elem)
        base_name = elem.display_name_pt if elem else safe_elem
        friendly_name = f"{base_name} — Amostra {existing_count + 1:02d}"

        if profile.client_width <= 0 or profile.client_height <= 0:
            profile.client_width = ref_w
            profile.client_height = ref_h
            profile.aspect_ratio = compute_aspect_ratio(ref_w, ref_h)

        reference = ElementReference(
            reference_id=ref_id,
            profile_id=profile.profile_id,
            element_id=safe_elem,
            friendly_name=friendly_name,
            template_id=saved_tpl.template_id,
            roi_id=roi_id,
            x=x,
            y=y,
            width=width,
            height=height,
            normalized_x=nx,
            normalized_y=ny,
            normalized_width=nw,
            normalized_height=nh,
            reference_width=ref_w,
            reference_height=ref_h,
            source_image_id=source_image_id,
            source_kind=source_kind,
            source_label=source_label,
            template_rel_path=saved_tpl.rel_path,
            template_sha256=saved_tpl.sha256,
            polarity=polarity,
            enabled=True,
            notes=notes.strip(),
            dpi=dpi if dpi is not None else profile.dpi,
            display_scale=display_scale if display_scale is not None else profile.display_scale,
            needs_review=False,
            schema_version=CALIBRATION_PROFILE_SCHEMA_VERSION,
            created_at=now,
            updated_at=now,
        )
        profile.references[ref_id] = reference
        profile.calibration_status = ElementStatus.CALIBRATED
        self._profiles.save(profile)
        return reference

    def update_existing_reference(
        self,
        profile: CalibrationProfile,
        reference_id: str,
        image_bgr: np.ndarray | None = None,
        x: int | None = None,
        y: int | None = None,
        width: int | None = None,
        height: int | None = None,
        source_image_id: str | None = None,
        source_kind: str | None = None,
        source_label: str | None = None,
        notes: str | None = None,
        polarity: SamplePolarity | None = None,
        enabled: bool | None = None,
        friendly_name: str | None = None,
    ) -> ElementReference:
        """Explicitly update a single reference without affecting any other reference."""
        ref = profile.references.get(reference_id)
        if ref is None:
            raise StorageError(f"Referência não encontrada: {reference_id}")

        existing_tpl = next(
            (
                t
                for t in self._templates.list_templates(profile_id=profile.profile_id)
                if t.template_id == ref.template_id
            ),
            None,
        )
        if existing_tpl is None:
            raise StorageError(
                f"Template associado à referência '{reference_id}' está ausente no repositório."
            )

        tpl_path = self._templates.resolve_template_path(existing_tpl)
        previous_png_bytes: bytes | None = None
        if tpl_path.exists() and tpl_path.is_file():
            previous_png_bytes = tpl_path.read_bytes()

        # Snapshot original state for rollback if profile save fails
        snapshot = (
            ref.x,
            ref.y,
            ref.width,
            ref.height,
            ref.normalized_x,
            ref.normalized_y,
            ref.normalized_width,
            ref.normalized_height,
            ref.reference_width,
            ref.reference_height,
            ref.source_image_id,
            ref.source_kind,
            ref.source_label,
            ref.template_sha256,
            ref.template_rel_path,
            ref.needs_review,
            ref.notes,
            ref.polarity,
            ref.enabled,
            ref.friendly_name,
            ref.updated_at,
        )

        wrote_new_png = False
        if (
            image_bgr is not None
            and x is not None
            and y is not None
            and width is not None
            and height is not None
        ):
            ref_h, ref_w = image_bgr.shape[:2]
            nx, ny, nw, nh = compute_normalized_roi(x, y, width, height, ref_w, ref_h)
            crop_bgr = crop_bgr_region(image_bgr, x, y, width, height)
            saved_tpl = self._templates.save_crop_png(crop_bgr, existing_tpl, overwrite=True)
            saved_path = self._templates.resolve_template_path(saved_tpl)
            if not saved_path.exists() or not saved_path.is_file():
                raise StorageError("Falha ao persistir o arquivo PNG atualizado da amostra.")
            wrote_new_png = True
            ref.template_sha256 = saved_tpl.sha256
            ref.template_rel_path = saved_tpl.rel_path
            ref.x, ref.y, ref.width, ref.height = x, y, width, height
            ref.normalized_x, ref.normalized_y, ref.normalized_width, ref.normalized_height = (
                nx,
                ny,
                nw,
                nh,
            )
            ref.reference_width, ref.reference_height = ref_w, ref_h
            if source_image_id is not None:
                ref.source_image_id = source_image_id
            if source_kind is not None:
                ref.source_kind = source_kind
            if source_label is not None:
                ref.source_label = source_label
            ref.needs_review = False
        else:
            if not tpl_path.exists() or not tpl_path.is_file():
                raise StorageError(
                    f"Arquivo PNG da amostra '{reference_id}' não encontrado em disco: {tpl_path.name}"
                )

        if notes is not None:
            ref.notes = notes.strip()
        if polarity is not None:
            ref.polarity = polarity
        if enabled is not None:
            ref.enabled = enabled
        if friendly_name is not None and friendly_name.strip():
            ref.friendly_name = friendly_name.strip()
        ref.updated_at = datetime.now().isoformat(timespec="seconds")

        try:
            self._profiles.save(profile)
        except Exception as exc:
            (
                ref.x,
                ref.y,
                ref.width,
                ref.height,
                ref.normalized_x,
                ref.normalized_y,
                ref.normalized_width,
                ref.normalized_height,
                ref.reference_width,
                ref.reference_height,
                ref.source_image_id,
                ref.source_kind,
                ref.source_label,
                ref.template_sha256,
                ref.template_rel_path,
                ref.needs_review,
                ref.notes,
                ref.polarity,
                ref.enabled,
                ref.friendly_name,
                ref.updated_at,
            ) = snapshot
            rollback_msg = ""
            if wrote_new_png and previous_png_bytes is not None:
                try:
                    tpl_path.write_bytes(previous_png_bytes)
                    rollback_msg = " (PNG anterior restaurado)"
                except OSError as rb_exc:
                    rollback_msg = f" (falha ao restaurar PNG anterior: {rb_exc})"
            raise StorageError(
                f"Falha ao salvar metadados da amostra{rollback_msg}: {exc}"
            ) from exc
        self._notify_template_invalidated(ref.template_id)
        return ref

    def delete_reference(self, profile: CalibrationProfile, reference_id: str) -> None:
        ref = profile.references.get(reference_id)
        if ref is None:
            raise StorageError(f"Referência não encontrada: {reference_id}")
        with contextlib.suppress(StorageError):
            self._templates.delete_template(ref.template_id)
        profile.references.pop(reference_id, None)
        self._profiles.save(profile)
        self._notify_template_invalidated(ref.template_id)

    def list_references(
        self,
        profile: CalibrationProfile,
        element_id: str | None = None,
    ) -> list[ElementReference]:
        refs = [
            r
            for r in profile.references.values()
            if element_id is None or r.element_id == element_id
        ]
        refs.sort(key=lambda r: r.created_at, reverse=True)
        return refs

    def create_template_from_roi(
        self,
        profile: CalibrationProfile,
        element_id: str,
        image_bgr: np.ndarray,
        x: int,
        y: int,
        width: int,
        height: int,
        source_capture_id: str | None = None,
        notes: str = "",
        polarity: SamplePolarity = SamplePolarity.POSITIVE,
    ) -> tuple[RegionOfInterest, VisualTemplate]:
        """Backward-compatible helper that saves an independent reference + PNG template."""
        src_id = compute_image_source_id(image_bgr, source_capture_id)
        ref = self.save_new_reference(
            profile=profile,
            element_id=element_id,
            image_bgr=image_bgr,
            x=x,
            y=y,
            width=width,
            height=height,
            source_image_id=src_id,
            source_kind="historical" if source_capture_id else "live",
            notes=notes,
            polarity=polarity,
        )
        roi = RegionOfInterest(
            roi_id=ref.roi_id,
            element_id=ref.element_id,
            profile_id=ref.profile_id,
            x=ref.x,
            y=ref.y,
            width=ref.width,
            height=ref.height,
            normalized_x=ref.normalized_x,
            normalized_y=ref.normalized_y,
            normalized_width=ref.normalized_width,
            normalized_height=ref.normalized_height,
            reference_width=ref.reference_width,
            reference_height=ref.reference_height,
            source_capture_id=source_capture_id,
            created_at=ref.created_at,
            updated_at=ref.updated_at,
        )
        tpl = next(
            t
            for t in self._templates.list_templates(profile_id=profile.profile_id)
            if t.template_id == ref.template_id
        )
        return (roi, tpl)

    @staticmethod
    def load_reference_image(path: Path) -> np.ndarray:
        """Load and validate an explicitly imported external or historical image as BGR."""
        if not path.exists() or not path.is_file() or is_reparse_or_symlink(path):
            raise CaptureError(f"Imagem inválida ou inacessível: {path}")
        if path.suffix.lower() not in ALLOWED_IMAGE_EXTENSIONS:
            raise CaptureError(f"Formato de imagem não suportado: {path.suffix}")
        size = path.stat().st_size
        if size <= 0 or size > MAX_IMPORT_IMAGE_BYTES:
            raise CaptureError("Tamanho da imagem fora dos limites permitidos (máx. 50 MB).")
        try:
            with Image.open(path) as img:
                img.verify()
            with Image.open(path) as img2:
                rgb = img2.convert("RGB")
                w, h = rgb.size
                if w <= 0 or h <= 0 or w > MAX_IMPORT_IMAGE_DIM or h > MAX_IMPORT_IMAGE_DIM:
                    raise CaptureError(f"Dimensões inválidas da imagem: {w}x{h}")
                arr_rgb = np.asarray(rgb, dtype=np.uint8)
        except CaptureError:
            raise
        except Exception as exc:
            raise CaptureError(f"Imagem corrompida ou ilegível: {exc}") from exc

        return cv2.cvtColor(arr_rgb, cv2.COLOR_RGB2BGR)

    def check_compatibility(
        self,
        profile: CalibrationProfile,
        window: WindowInfo | None,
    ) -> CompatibilityReport:
        return validate_profile_compatibility(profile, window)

    def get_calibration_storage_bytes(self) -> int:
        total = self._templates.get_total_bytes()
        if self._paths.calibration_profiles_dir.exists():
            for item in self._paths.calibration_profiles_dir.glob("*.json"):
                if not is_reparse_or_symlink(item):
                    with contextlib.suppress(OSError):
                        total += item.stat().st_size
        return total

    def rename_profile(self, profile_id: str, new_name: str) -> CalibrationProfile:
        cleaned = new_name.strip()
        if not cleaned:
            raise ValueError("Nome do perfil não pode ser vazio.")
        profile = self._profiles.load(profile_id)
        profile.name = cleaned
        self._profiles.save(profile)
        return profile

    def set_profile_archived(self, profile_id: str, archived: bool) -> CalibrationProfile:
        profile = self._profiles.load(profile_id)
        profile.archived = archived
        self._profiles.save(profile)
        return profile

    def delete_profile_and_templates(self, profile_id: str) -> int:
        """Delete a profile and only its own templates, preserving all external files."""
        profile = self._profiles.load(profile_id)
        templates = self._templates.list_templates(profile_id=profile.profile_id)
        for tpl in templates:
            self._templates.delete_template(tpl.template_id)
        self._profiles.delete(profile.profile_id)
        return len(templates)

    def export_profile_package(self, profile_id: str, output_zip: Path) -> Path:
        """Export a single profile, its references, and its templates into a validated ZIP."""
        profile = self.load_and_reconcile_profile(profile_id)
        templates = self._templates.list_templates(profile_id=profile.profile_id)

        output_zip.parent.mkdir(parents=True, exist_ok=True)
        if is_reparse_or_symlink(output_zip.parent):
            raise StoragePathUnsafeError("Diretório de destino contém link ou junction.")

        manifest_files: list[dict[str, object]] = []
        tmp_zip: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                dir=output_zip.parent, prefix=".profexp_", suffix=".tmp", delete=False
            ) as tmp:
                tmp_zip = Path(tmp.name)

            with zipfile.ZipFile(tmp_zip, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
                prof_bytes = (
                    json.dumps(asdict(profile), indent=2, ensure_ascii=False) + "\n"
                ).encode("utf-8")
                zf.writestr("profile.json", prof_bytes)
                manifest_files.append(
                    {
                        "path": "profile.json",
                        "size_bytes": len(prof_bytes),
                        "sha256": _sha256_bytes(prof_bytes),
                    }
                )

                tpl_meta_list: list[dict[str, object]] = []
                for tpl in templates:
                    t_path = self._templates.resolve_template_path(tpl)
                    if not t_path.exists():
                        continue
                    data = t_path.read_bytes()
                    rel = f"templates/{tpl.element_id}/{tpl.filename}"
                    zf.writestr(rel, data)
                    manifest_files.append(
                        {
                            "path": rel,
                            "size_bytes": len(data),
                            "sha256": _sha256_bytes(data),
                        }
                    )
                    tpl_meta_list.append(asdict(tpl))

                tpl_json_bytes = (
                    json.dumps(tpl_meta_list, indent=2, ensure_ascii=False) + "\n"
                ).encode("utf-8")
                zf.writestr("templates.json", tpl_json_bytes)
                manifest_files.append(
                    {
                        "path": "templates.json",
                        "size_bytes": len(tpl_json_bytes),
                        "sha256": _sha256_bytes(tpl_json_bytes),
                    }
                )

                manifest = {
                    "schema_version": 1,
                    "package_type": "calibration_profile",
                    "profile_id": profile.profile_id,
                    "exported_at": datetime.now().isoformat(timespec="seconds"),
                    "files": manifest_files,
                }
                zf.writestr(
                    "MANIFEST.json",
                    (json.dumps(manifest, indent=2, ensure_ascii=False) + "\n").encode("utf-8"),
                )

            os.replace(tmp_zip, output_zip)
            tmp_zip = None
        finally:
            if tmp_zip is not None and tmp_zip.exists():
                with contextlib.suppress(OSError):
                    tmp_zip.unlink(missing_ok=True)

        return output_zip

    def import_profile_package(
        self,
        zip_path: Path,
        import_as_new_on_collision: bool = True,
    ) -> CalibrationProfile:
        """4-phase validated import supporting both schema v1 and v2 packages."""
        if not zip_path.exists() or is_reparse_or_symlink(zip_path):
            raise StorageError(f"Pacote de perfil inacessível: {zip_path}")

        with zipfile.ZipFile(zip_path, mode="r") as zf:
            infos = zf.infolist()
            if len(infos) > MAX_PROFILE_PACKAGE_FILES:
                raise StorageError("Pacote excede a quantidade máxima de arquivos permitida.")

            names_exact: set[str] = set()
            names_lower: set[str] = set()
            declared_total = 0

            for info in infos:
                name = info.filename
                if (
                    name.startswith("/")
                    or name.startswith("\\")
                    or ".." in name.split("/")
                    or ".." in name.split("\\")
                    or ":" in name
                    or "\x00" in name
                ):
                    raise StoragePathUnsafeError(f"Caminho inseguro no pacote: {name}")
                if (info.external_attr >> 16) & 0o170000 == 0o120000:
                    raise StoragePathUnsafeError(f"Link simbólico não permitido no pacote: {name}")
                if name in names_exact or name.lower() in names_lower:
                    raise StorageError(f"Entrada duplicada ou colisão de nome no Windows: {name}")
                names_exact.add(name)
                names_lower.add(name.lower())

                if info.file_size > MAX_PROFILE_PACKAGE_ENTRY_BYTES:
                    raise StorageError(f"Arquivo excede limite individual: {name}")
                declared_total += info.file_size
                if declared_total > MAX_PROFILE_PACKAGE_BYTES:
                    raise StorageError("Pacote excede o tamanho máximo permitido (100 MB).")
                if (
                    info.compress_size > 0
                    and info.file_size > 1024 * 1024
                    and (info.file_size / info.compress_size) > MAX_ZIP_COMPRESSION_RATIO
                ):
                    raise StorageError(f"Taxa de compressão suspeita detectada em: {name}")

            bad = zf.testzip()
            if bad is not None:
                raise StorageError(f"Pacote corrompido em: {bad}")

            if "MANIFEST.json" not in names_exact or "profile.json" not in names_exact:
                raise StorageError("Pacote inválido: MANIFEST.json ou profile.json ausente.")

            def _read_bounded(member_name: str, running_total: list[int]) -> bytes:
                chunks: list[bytes] = []
                with zf.open(member_name, "r") as stream:
                    while True:
                        chunk = stream.read(65536)
                        if not chunk:
                            break
                        running_total[0] += len(chunk)
                        if running_total[0] > MAX_PROFILE_PACKAGE_BYTES:
                            raise StorageError("Tamanho real descompactado excede 100 MB.")
                        chunks.append(chunk)
                return b"".join(chunks)

            real_total = [0]
            manifest = json.loads(_read_bounded("MANIFEST.json", real_total).decode("utf-8"))
            if manifest.get("package_type") != "calibration_profile":
                raise StorageError("Tipo de pacote incompatível.")

            manifest_files = manifest.get("files")
            if not isinstance(manifest_files, list):
                raise StorageError("Manifesto inválido: lista 'files' ausente.")

            declared_paths: set[str] = set()
            loaded_blobs: dict[str, bytes] = {}
            for entry in manifest_files:
                rel = str(entry.get("path", ""))
                if rel not in names_exact:
                    raise StorageError(f"Arquivo listado no manifesto ausente no ZIP: {rel}")
                if rel in declared_paths:
                    raise StorageError(f"Arquivo duplicado no manifesto: {rel}")
                declared_paths.add(rel)
                data = _read_bounded(rel, real_total)
                if _sha256_bytes(data) != entry.get("sha256"):
                    raise StorageError(f"Hash SHA-256 divergente no pacote para: {rel}")
                loaded_blobs[rel] = data

            undeclared = names_exact - declared_paths - {"MANIFEST.json"}
            if undeclared:
                raise StorageError(
                    f"Pacote contém arquivos não declarados no manifesto: {sorted(undeclared)[0]}"
                )

            profile_raw = json.loads(loaded_blobs["profile.json"].decode("utf-8"))
            profile = self._profiles.deserialize_profile(profile_raw)

            staged_templates: list[tuple[VisualTemplate, np.ndarray]] = []
            old_to_new_tpl_id: dict[str, str] = {}
            if "templates.json" in loaded_blobs:
                tpls_raw = json.loads(loaded_blobs["templates.json"].decode("utf-8"))
                if not isinstance(tpls_raw, list):
                    raise StorageError("Arquivo templates.json inválido.")
                for item in tpls_raw:
                    if not isinstance(item, dict):
                        raise StorageError("Registro de template inválido em templates.json.")
                    eid = validate_safe_id(str(item["element_id"]), "element_id")
                    fname = Path(str(item["filename"])).name
                    rel_in_zip = f"templates/{eid}/{fname}"
                    if rel_in_zip not in loaded_blobs:
                        raise StorageError(f"Template declarado ausente no pacote: {rel_in_zip}")
                    png_bytes = loaded_blobs[rel_in_zip]
                    arr = np.frombuffer(png_bytes, dtype=np.uint8)
                    bgr = cv2.imdecode(arr, cv2.IMREAD_COLOR)
                    if bgr is None or bgr.shape[0] <= 0 or bgr.shape[1] <= 0:
                        raise StorageError(f"Template PNG corrompido: {rel_in_zip}")
                    if bgr.shape[1] > MAX_IMPORT_IMAGE_DIM or bgr.shape[0] > MAX_IMPORT_IMAGE_DIM:
                        raise StorageError(f"Dimensões inválidas do template: {rel_in_zip}")
                    old_tid = str(item.get("template_id", ""))
                    new_tid = f"tpl_{uuid.uuid4().hex[:10]}"
                    if old_tid:
                        old_to_new_tpl_id[old_tid] = new_tid
                    tpl_obj = VisualTemplate(
                        template_id=new_tid,
                        element_id=eid,
                        profile_id=profile.profile_id,
                        roi_id=str(item.get("roi_id", "")),
                        filename=fname,
                        rel_path=f"{profile.profile_id}/{eid}/{fname}",
                        width=int(bgr.shape[1]),
                        height=int(bgr.shape[0]),
                        sha256="",
                        created_at=str(
                            item.get("created_at", datetime.now().isoformat(timespec="seconds"))
                        ),
                        source_capture_id=item.get("source_capture_id"),
                        notes=str(item.get("notes", "")),
                        status=ElementStatus(
                            str(item.get("status", ElementStatus.CALIBRATED.value))
                        ),
                        polarity=SamplePolarity(
                            str(item.get("polarity", SamplePolarity.POSITIVE.value))
                        ),
                        enabled=bool(item.get("enabled", True)),
                    )
                    staged_templates.append((tpl_obj, bgr))

        existing_ids = {p.profile_id for p in self._profiles.list_profiles(include_archived=True)}
        target_profile_id = profile.profile_id
        if profile.profile_id in existing_ids:
            if not import_as_new_on_collision:
                raise StorageError(f"Já existe um perfil com ID '{profile.profile_id}'.")
            target_profile_id = f"prof_{uuid.uuid4().hex[:10]}"
            profile.profile_id = target_profile_id
            profile.name = f"{profile.name} (Importado)"

        tpl_by_new_id = {tpl_obj.template_id: tpl_obj for tpl_obj, _ in staged_templates}
        for tpl_obj, _ in staged_templates:
            tpl_obj.profile_id = target_profile_id
            tpl_obj.rel_path = f"{target_profile_id}/{tpl_obj.element_id}/{tpl_obj.filename}"

        for roi in profile.elements.values():
            roi.profile_id = target_profile_id

        for ref in profile.references.values():
            ref.profile_id = target_profile_id
            mapped_tid = old_to_new_tpl_id.get(ref.template_id, ref.template_id)
            ref.template_id = mapped_tid
            matched_tpl = tpl_by_new_id.get(mapped_tid)
            if matched_tpl is not None:
                ref.template_rel_path = matched_tpl.rel_path
            else:
                ref.template_rel_path = ""
                ref.needs_review = True

        saved_tpl_ids: list[str] = []
        try:
            self._profiles.save(profile)
            for tpl_obj, bgr in staged_templates:
                self._templates.save_crop_png(bgr, tpl_obj, overwrite=True)
                saved_tpl_ids.append(tpl_obj.template_id)
        except Exception as exc:
            for tid in saved_tpl_ids:
                with contextlib.suppress(Exception):
                    self._templates.delete_template(tid)
            with contextlib.suppress(Exception):
                self._profiles.delete(profile.profile_id)
            raise StorageError(
                f"Falha ao persistir importação; dados anteriores preservados: {exc}"
            ) from exc

        return self.load_and_reconcile_profile(profile.profile_id)

    def register_custom_element(
        self,
        profile: CalibrationProfile,
        element_id: str,
        context: str,
        display_name_pt: str,
        description_pt: str = "",
    ) -> CatalogElement:
        elem = CatalogElement(
            element_id=validate_safe_id(element_id, "element_id"),
            context=context.strip() or "Personalizado",
            display_name_pt=display_name_pt.strip() or element_id,
            description_pt=description_pt.strip(),
            status=ElementStatus.OBSERVED,
            is_custom=True,
        )
        self._catalog.register_custom(elem)
        profile.custom_elements = [
            e for e in profile.custom_elements if e.element_id != elem.element_id
        ]
        profile.custom_elements.append(elem)
        self._profiles.save(profile)
        return elem
