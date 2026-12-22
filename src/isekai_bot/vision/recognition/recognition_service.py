"""High-level template recognition service using calibrated ElementReferences."""

from __future__ import annotations

import time
from pathlib import Path

import cv2
import numpy as np

from isekai_bot.core.exceptions import StorageError
from isekai_bot.platform.windows.window_models import WindowInfo
from isekai_bot.vision.calibration.catalog import ElementCatalog
from isekai_bot.vision.calibration.models import (
    CalibrationProfile,
    CompatibilityStatus,
    ElementReference,
    SamplePolarity,
)
from isekai_bot.vision.calibration.validation import validate_profile_compatibility
from isekai_bot.vision.recognition.models import (
    BoundingBox,
    ElementRecognitionResult,
    ProfileReadinessReport,
    RecognitionStatus,
)
from isekai_bot.vision.recognition.template_cache import TemplateCache
from isekai_bot.vision.recognition.template_matcher import RawMatchOutcome, TemplateMatcher

MVP_REQUIRED_ELEMENTS: tuple[str, ...] = (
    "forge.auto_button",
    "forge.auto_dialog",
    "forge.rarity_selector",
    "forge.hammer_max_button",
    "forge.start_button",
    "equipment.result_item",
    "equipment.comparison_dialog",
    "equipment.comparison_indicator_region",
    "equipment.equip_button",
    "equipment.sell_button",
)


class RecognitionService:
    """Recognizes calibrated UI elements in BGR frames without modifying game state."""

    def __init__(
        self,
        templates_dir: Path,
        catalog: ElementCatalog | None = None,
        cache: TemplateCache | None = None,
        matcher: TemplateMatcher | None = None,
        default_threshold: float = 0.80,
        search_margin_px: int = 32,
        element_thresholds: dict[str, float] | None = None,
    ) -> None:
        self._templates_dir = templates_dir
        self._catalog = catalog or ElementCatalog()
        self._cache = cache or TemplateCache()
        self._matcher = matcher or TemplateMatcher()
        self._default_threshold = default_threshold
        self._search_margin_px = max(0, search_margin_px)
        self._element_thresholds = dict(element_thresholds or {})

    @property
    def cache(self) -> TemplateCache:
        return self._cache

    def get_threshold(self, element_id: str, override: float | None = None) -> float:
        if override is not None:
            return float(override)
        return float(self._element_thresholds.get(element_id, self._default_threshold))

    def inspect_profile_readiness(
        self,
        profile: CalibrationProfile,
        window: WindowInfo | None = None,
    ) -> ProfileReadinessReport:
        ready: list[str] = []
        missing: list[str] = []
        needs_review: list[str] = []
        disabled_only: list[str] = []

        compat_ok = True
        compat_note = ""
        if window is not None:
            compat = validate_profile_compatibility(profile, window)
            if compat.status in (
                CompatibilityStatus.INCOMPATIBLE,
                CompatibilityStatus.REVIEW_REQUIRED,
            ):
                compat_ok = False
                compat_note = f" | Compatibilidade: {compat.status.value}"

        for eid in MVP_REQUIRED_ELEMENTS:
            refs = [
                r
                for r in profile.references.values()
                if r.element_id == eid and r.profile_id == profile.profile_id
            ]
            if not refs:
                missing.append(eid)
                continue

            candidate_pos = [
                r
                for r in refs
                if r.enabled
                and not r.needs_review
                and r.polarity == SamplePolarity.POSITIVE
                and r.width > 0
                and r.height > 0
            ]
            verified_pos = []
            integrity_failed = False
            for r in candidate_pos:
                try:
                    self._cache.get_or_load(self._templates_dir, r)
                    verified_pos.append(r)
                except StorageError:
                    integrity_failed = True

            if verified_pos:
                ready.append(eid)
            elif integrity_failed or any(r.needs_review for r in refs):
                needs_review.append(eid)
            else:
                disabled_only.append(eid)

        is_ready = (
            compat_ok and len(missing) == 0 and len(needs_review) == 0 and len(disabled_only) == 0
        )
        summary = (
            f"{len(ready)}/{len(MVP_REQUIRED_ELEMENTS)} elementos MVP prontos{compat_note}"
            if not is_ready
            else f"Perfil '{profile.name}' pronto para reconhecimento MVP ({len(ready)}/{len(MVP_REQUIRED_ELEMENTS)})."
        )
        return ProfileReadinessReport(
            profile_id=profile.profile_id,
            profile_name=profile.name,
            ready_elements=ready,
            missing_elements=missing,
            needs_review_elements=needs_review,
            disabled_only_elements=disabled_only,
            is_mvp_ready=is_ready,
            summary_pt=summary,
        )

    def _resolve_friendly_name(self, element_id: str) -> str:
        elem = self._catalog.get(element_id)
        return elem.display_name_pt if elem is not None else element_id

    @staticmethod
    def _compute_search_region(
        frame_w: int,
        frame_h: int,
        profile: CalibrationProfile,
        ref: ElementReference,
        margin_px: int,
        diagnostic_wide_search: bool,
    ) -> BoundingBox:
        if diagnostic_wide_search:
            return BoundingBox(x=0, y=0, width=frame_w, height=frame_h)

        op_roi = profile.elements.get(ref.element_id)
        if op_roi is not None and op_roi.width >= ref.width and op_roi.height >= ref.height:
            x0 = max(0, op_roi.x)
            y0 = max(0, op_roi.y)
            x1 = min(frame_w, op_roi.x + op_roi.width)
            y1 = min(frame_h, op_roi.y + op_roi.height)
            if (x1 - x0) >= ref.width and (y1 - y0) >= ref.height:
                return BoundingBox(x=x0, y=y0, width=x1 - x0, height=y1 - y0)

        x0 = max(0, ref.x - margin_px)
        y0 = max(0, ref.y - margin_px)
        x1 = min(frame_w, ref.x + ref.width + margin_px)
        y1 = min(frame_h, ref.y + ref.height + margin_px)
        return BoundingBox(x=x0, y=y0, width=max(1, x1 - x0), height=max(1, y1 - y0))

    @staticmethod
    def _clamp_box(box: BoundingBox, frame_w: int, frame_h: int) -> BoundingBox:
        rx0 = max(0, box.x)
        ry0 = max(0, box.y)
        rx1 = min(frame_w, box.x + box.width)
        ry1 = min(frame_h, box.y + box.height)
        return BoundingBox(x=rx0, y=ry0, width=max(1, rx1 - rx0), height=max(1, ry1 - ry0))

    def _match_in_hierarchy(
        self,
        frame_gray: np.ndarray,
        frame_w: int,
        frame_h: int,
        profile: CalibrationProfile,
        ref: ElementReference,
        template_gray: np.ndarray,
        threshold: float,
        diagnostic_wide_search: bool,
        search_region_override: BoundingBox | None,
        context_region: BoundingBox | None,
        adaptive_search: bool,
        allow_border_mask: bool,
    ) -> tuple[BoundingBox, RawMatchOutcome, str]:
        def _run_on(
            reg: BoundingBox, masked: bool = False, multiscale: bool = False
        ) -> RawMatchOutcome:
            crop = frame_gray[reg.y : reg.y + reg.height, reg.x : reg.x + reg.width]
            if masked:
                return self._matcher.match_gray_border_masked(crop, template_gray, threshold)
            if multiscale:
                return self._matcher.match_gray_multiscale(crop, template_gray, threshold)
            return self._matcher.match_gray(crop, template_gray, threshold)

        def _is_hit(out: RawMatchOutcome) -> bool:
            return out.valid and out.local_box is not None and out.score >= threshold

        def _is_ambiguous(out: RawMatchOutcome) -> bool:
            return out.valid and "ambígua" in out.reason.lower()

        if search_region_override is not None:
            reg = self._clamp_box(search_region_override, frame_w, frame_h)
            out = _run_on(reg)
            if not _is_hit(out) and not _is_ambiguous(out) and allow_border_mask:
                masked_out = _run_on(reg, masked=True)
                if _is_hit(masked_out) or _is_ambiguous(masked_out):
                    return (reg, masked_out, "override_border_masked")
            return (reg, out, "override")

        # Level 1: Expected region
        reg1 = self._resolve_search_region_for_ref(
            frame_w, frame_h, profile, ref, diagnostic_wide_search
        )
        out1 = _run_on(reg1)
        if _is_hit(out1) or _is_ambiguous(out1):
            return (reg1, out1, "level1_expected")

        if allow_border_mask:
            out1_m = _run_on(reg1, masked=True)
            if _is_hit(out1_m) or _is_ambiguous(out1_m):
                return (reg1, out1_m, "level1_border_masked")

        if not adaptive_search or diagnostic_wide_search:
            return (reg1, out1, "level1_expected")

        # Level 2: Controlled expanded region (+/- 160px or 3x search margin)
        exp_margin = max(160, self._search_margin_px * 3)
        reg2 = self._clamp_box(
            BoundingBox(
                x=reg1.x - exp_margin,
                y=reg1.y - exp_margin,
                width=reg1.width + exp_margin * 2,
                height=reg1.height + exp_margin * 2,
            ),
            frame_w,
            frame_h,
        )
        out2 = _run_on(reg2)
        if _is_hit(out2) or _is_ambiguous(out2):
            return (reg2, out2, "level2_expanded")
        if allow_border_mask:
            out2_m = _run_on(reg2, masked=True)
            if _is_hit(out2_m) or _is_ambiguous(out2_m):
                return (reg2, out2_m, "level2_border_masked")

        # Level 3: Parent visual context region (if available)
        best_reg, best_out, best_lvl = (
            (reg2, out2, "level2_expanded")
            if out2.score > out1.score
            else (reg1, out1, "level1_expected")
        )
        if context_region is not None:
            reg3 = self._clamp_box(context_region, frame_w, frame_h)
            out3 = _run_on(reg3)
            if _is_hit(out3) or _is_ambiguous(out3):
                return (reg3, out3, "level3_context")
            if allow_border_mask:
                out3_m = _run_on(reg3, masked=True)
                if _is_hit(out3_m) or _is_ambiguous(out3_m):
                    return (reg3, out3_m, "level3_context_masked")
            if out3.score > best_out.score:
                best_reg, best_out, best_lvl = reg3, out3, "level3_context"

        # Level 4: Bounded multiscale [0.95, 1.05] on context or expanded region
        scale_reg = (
            self._clamp_box(context_region, frame_w, frame_h)
            if context_region is not None
            else reg2
        )
        out4 = _run_on(scale_reg, multiscale=True)
        if _is_hit(out4) or _is_ambiguous(out4):
            return (scale_reg, out4, "level4_multiscale")
        if out4.score > best_out.score:
            return (scale_reg, out4, "level4_multiscale")

        return (best_reg, best_out, best_lvl)

    def recognize_element(
        self,
        frame_bgr: np.ndarray,
        profile: CalibrationProfile,
        element_id: str,
        session_id: str = "",
        frame_id: str = "",
        threshold_override: float | None = None,
        window: WindowInfo | None = None,
        diagnostic_wide_search: bool = False,
        search_region_override: BoundingBox | None = None,
        context_region: BoundingBox | None = None,
        adaptive_search: bool = True,
        allow_border_mask: bool = False,
    ) -> ElementRecognitionResult:
        t0 = time.perf_counter()
        friendly = self._resolve_friendly_name(element_id)
        threshold = self.get_threshold(element_id, threshold_override)

        if frame_bgr is None or frame_bgr.size == 0:
            return ElementRecognitionResult(
                element_id=element_id,
                friendly_name=friendly,
                status=RecognitionStatus.ERROR,
                threshold=threshold,
                reason="Frame vazio ou indisponível.",
                duration_ms=(time.perf_counter() - t0) * 1000.0,
                session_id=session_id,
                frame_id=frame_id,
            )

        frame_h, frame_w = frame_bgr.shape[:2]

        if window is not None:
            compat = validate_profile_compatibility(profile, window)
            if compat.status == CompatibilityStatus.INCOMPATIBLE:
                return ElementRecognitionResult(
                    element_id=element_id,
                    friendly_name=friendly,
                    status=RecognitionStatus.INCOMPATIBLE,
                    threshold=threshold,
                    reason="; ".join(compat.reasons),
                    duration_ms=(time.perf_counter() - t0) * 1000.0,
                    session_id=session_id,
                    frame_id=frame_id,
                )

        if (
            not diagnostic_wide_search
            and profile.client_width > 0
            and profile.client_height > 0
            and (frame_w != profile.client_width or frame_h != profile.client_height)
        ):
            return ElementRecognitionResult(
                element_id=element_id,
                friendly_name=friendly,
                status=RecognitionStatus.INCOMPATIBLE,
                threshold=threshold,
                reason=(
                    f"Resolução do frame ({frame_w}x{frame_h}) diverge do perfil "
                    f"({profile.client_width}x{profile.client_height})."
                ),
                duration_ms=(time.perf_counter() - t0) * 1000.0,
                session_id=session_id,
                frame_id=frame_id,
            )

        all_refs = [r for r in profile.references.values() if r.element_id == element_id]
        if not all_refs:
            return ElementRecognitionResult(
                element_id=element_id,
                friendly_name=friendly,
                status=RecognitionStatus.NOT_CALIBRATED,
                threshold=threshold,
                reason="Nenhuma referência calibrada para este elemento.",
                duration_ms=(time.perf_counter() - t0) * 1000.0,
                session_id=session_id,
                frame_id=frame_id,
            )

        pos_refs = [
            r
            for r in all_refs
            if r.enabled and not r.needs_review and r.polarity == SamplePolarity.POSITIVE
        ]
        neg_refs = [
            r
            for r in all_refs
            if r.enabled and not r.needs_review and r.polarity == SamplePolarity.NEGATIVE
        ]

        if not pos_refs:
            return ElementRecognitionResult(
                element_id=element_id,
                friendly_name=friendly,
                status=RecognitionStatus.INVALID_REFERENCE,
                threshold=threshold,
                reason="Nenhuma amostra positiva habilitada e revisada disponível.",
                duration_ms=(time.perf_counter() - t0) * 1000.0,
                session_id=session_id,
                frame_id=frame_id,
            )

        frame_gray = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2GRAY)

        best_result: ElementRecognitionResult | None = None
        invalid_errors: list[str] = []

        for ref in pos_refs:
            if (
                not diagnostic_wide_search
                and ref.reference_width > 0
                and ref.reference_height > 0
                and (ref.reference_width != frame_w or ref.reference_height != frame_h)
            ):
                invalid_errors.append(
                    f"Amostra {ref.reference_id} calibrada em {ref.reference_width}x{ref.reference_height}."
                )
                continue

            try:
                cached = self._cache.get_or_load(self._templates_dir, ref)
            except StorageError as exc:
                invalid_errors.append(str(exc))
                continue

            region, outcome, search_level = self._match_in_hierarchy(
                frame_gray=frame_gray,
                frame_w=frame_w,
                frame_h=frame_h,
                profile=profile,
                ref=ref,
                template_gray=cached.gray,
                threshold=threshold,
                diagnostic_wide_search=diagnostic_wide_search,
                search_region_override=search_region_override,
                context_region=context_region,
                adaptive_search=adaptive_search,
                allow_border_mask=(allow_border_mask or element_id == "forge.rarity_selector"),
            )

            if not outcome.valid:
                invalid_errors.append(outcome.reason)
                continue

            detected_box: BoundingBox | None = None
            if outcome.local_box is not None:
                detected_box = BoundingBox(
                    x=region.x + outcome.local_box.x,
                    y=region.y + outcome.local_box.y,
                    width=outcome.local_box.width,
                    height=outcome.local_box.height,
                )

            if "ambígua" in outcome.reason.lower():
                status = RecognitionStatus.AMBIGUOUS
            elif detected_box is not None and outcome.score >= threshold:
                status = RecognitionStatus.DETECTED
            else:
                status = RecognitionStatus.NOT_DETECTED

            candidate = ElementRecognitionResult(
                element_id=element_id,
                friendly_name=friendly,
                status=status,
                reference_id=ref.reference_id,
                search_region=region,
                detected_box=detected_box,
                score=outcome.score,
                threshold=threshold,
                second_best_score=outcome.second_best_score,
                reason=outcome.reason,
                duration_ms=0.0,
                session_id=session_id,
                frame_id=frame_id,
                is_diagnostic_wide_search=diagnostic_wide_search,
                calibrated_box=BoundingBox(x=ref.x, y=ref.y, width=ref.width, height=ref.height),
                search_level=search_level,
            )
            if best_result is None or candidate.score > best_result.score:
                best_result = candidate

        if best_result is None:
            return ElementRecognitionResult(
                element_id=element_id,
                friendly_name=friendly,
                status=RecognitionStatus.INVALID_REFERENCE,
                threshold=threshold,
                reason=" | ".join(invalid_errors) or "Falha ao carregar referências.",
                duration_ms=(time.perf_counter() - t0) * 1000.0,
                session_id=session_id,
                frame_id=frame_id,
                is_diagnostic_wide_search=diagnostic_wide_search,
            )

        # Evaluate negative contrast samples if a positive detection occurred
        best_neg_score: float | None = None
        if best_result.status == RecognitionStatus.DETECTED and neg_refs:
            for nref in neg_refs:
                try:
                    ncached = self._cache.get_or_load(self._templates_dir, nref)
                except StorageError:
                    continue
                nregion = best_result.search_region or BoundingBox(0, 0, frame_w, frame_h)
                ncrop = frame_gray[
                    nregion.y : nregion.y + nregion.height,
                    nregion.x : nregion.x + nregion.width,
                ]
                n_outcome = self._matcher.match_gray(ncrop, ncached.gray, threshold)
                if n_outcome.valid and (best_neg_score is None or n_outcome.score > best_neg_score):
                    best_neg_score = n_outcome.score

            if best_neg_score is not None and best_neg_score >= best_result.score - 0.03:
                best_result = ElementRecognitionResult(
                    element_id=best_result.element_id,
                    friendly_name=best_result.friendly_name,
                    status=RecognitionStatus.AMBIGUOUS,
                    reference_id=best_result.reference_id,
                    search_region=best_result.search_region,
                    detected_box=best_result.detected_box,
                    score=best_result.score,
                    threshold=best_result.threshold,
                    second_best_score=best_result.second_best_score,
                    negative_score=best_neg_score,
                    reason=(
                        f"Amostra negativa concorrente ({best_neg_score:.3f}) "
                        f"muito próxima da positiva ({best_result.score:.3f})."
                    ),
                    duration_ms=(time.perf_counter() - t0) * 1000.0,
                    session_id=session_id,
                    frame_id=frame_id,
                    is_diagnostic_wide_search=diagnostic_wide_search,
                    calibrated_box=best_result.calibrated_box,
                    search_level=best_result.search_level,
                )
                return best_result

        return ElementRecognitionResult(
            element_id=best_result.element_id,
            friendly_name=best_result.friendly_name,
            status=best_result.status,
            reference_id=best_result.reference_id,
            search_region=best_result.search_region,
            detected_box=best_result.detected_box,
            score=best_result.score,
            threshold=best_result.threshold,
            second_best_score=best_result.second_best_score,
            negative_score=best_neg_score,
            reason=best_result.reason,
            duration_ms=(time.perf_counter() - t0) * 1000.0,
            session_id=session_id,
            frame_id=frame_id,
            is_diagnostic_wide_search=diagnostic_wide_search,
            calibrated_box=best_result.calibrated_box,
            search_level=best_result.search_level,
        )

    def _resolve_search_region_for_ref(
        self,
        frame_w: int,
        frame_h: int,
        profile: CalibrationProfile,
        ref: ElementReference,
        diagnostic_wide_search: bool,
    ) -> BoundingBox:
        return self._compute_search_region(
            frame_w=frame_w,
            frame_h=frame_h,
            profile=profile,
            ref=ref,
            margin_px=self._search_margin_px,
            diagnostic_wide_search=diagnostic_wide_search,
        )

    def recognize_elements(
        self,
        frame_bgr: np.ndarray,
        profile: CalibrationProfile,
        element_ids: list[str] | tuple[str, ...],
        session_id: str = "",
        frame_id: str = "",
        window: WindowInfo | None = None,
        diagnostic_wide_search: bool = False,
    ) -> dict[str, ElementRecognitionResult]:
        return {
            eid: self.recognize_element(
                frame_bgr=frame_bgr,
                profile=profile,
                element_id=eid,
                session_id=session_id,
                frame_id=frame_id,
                window=window,
                diagnostic_wide_search=diagnostic_wide_search,
            )
            for eid in element_ids
        }
