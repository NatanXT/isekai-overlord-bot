"""High-level game screen state detector combining template recognition and color analysis."""

from __future__ import annotations

import time

import numpy as np

from isekai_bot.platform.windows.window_models import WindowInfo
from isekai_bot.vision.calibration.models import (
    CalibrationProfile,
    CompatibilityStatus,
    SamplePolarity,
)
from isekai_bot.vision.calibration.validation import validate_profile_compatibility
from isekai_bot.vision.recognition.color_analyzer import ColorAnalyzer
from isekai_bot.vision.recognition.hammer_analyzer import (
    HammerDropdownAnalyzer,
    parse_quantity_from_element_id,
)
from isekai_bot.vision.recognition.models import (
    BoundingBox,
    ElementRecognitionResult,
    GameScreenState,
    GameStateSnapshot,
    HammerOptionCandidate,
    HammerRecognitionResult,
    IndicatorAnalysisResult,
    RarityRecognitionResult,
    RaritySelectorState,
    RecognitionStatus,
)
from isekai_bot.vision.recognition.recognition_service import RecognitionService

STATE_INSPECTION_ELEMENTS: tuple[str, ...] = (
    "state.error_dialog",
    "state.confirmation_dialog",
    "state.loading",
    "state.no_resources",
    "equipment.comparison_dialog",
    "equipment.new_item_panel",
    "equipment.equip_button",
    "equipment.sell_button",
    "equipment.indicator_up",
    "equipment.indicator_down",
    "equipment.result_item",
    "forge.auto_dialog",
    "forge.rarity_selector",
    "forge.rarity_options_region",
    "forge.hammer_selector",
    "forge.hammer_options_region",
    "forge.hammer_max_button",
    "forge.start_button",
    "forge.auto_button",
    "rarity.legendary",
    "rarity.mythic",
    "rarity.sacred",
)

RARITY_LABELS_PT: dict[str, str] = {
    "rarity.legendary": "Lendário",
    "rarity.mythic": "Mítico",
    "rarity.sacred": "Sagrado",
}


class GameStateDetector:
    """Interprets the current UI state of a captured frame using a CalibrationProfile."""

    def __init__(
        self,
        recognition_service: RecognitionService,
        color_analyzer: ColorAnalyzer | None = None,
        hammer_analyzer: HammerDropdownAnalyzer | None = None,
    ) -> None:
        self._recognition = recognition_service
        self._color = color_analyzer or ColorAnalyzer()
        self._hammer_analyzer = hammer_analyzer or HammerDropdownAnalyzer()

    @staticmethod
    def _is_detected(results: dict[str, ElementRecognitionResult], element_id: str) -> bool:
        res = results.get(element_id)
        return res is not None and res.status == RecognitionStatus.DETECTED

    @staticmethod
    def _resolve_indicator_region(
        frame_w: int,
        frame_h: int,
        profile: CalibrationProfile,
    ) -> BoundingBox | None:
        op_roi = profile.elements.get("equipment.comparison_indicator_region")
        if op_roi is not None and op_roi.width > 0 and op_roi.height > 0:
            x0 = max(0, op_roi.x)
            y0 = max(0, op_roi.y)
            x1 = min(frame_w, op_roi.x + op_roi.width)
            y1 = min(frame_h, op_roi.y + op_roi.height)
            if x1 > x0 and y1 > y0:
                return BoundingBox(x=x0, y=y0, width=x1 - x0, height=y1 - y0)

        for ref in profile.references.values():
            if (
                ref.element_id == "equipment.comparison_indicator_region"
                and ref.enabled
                and not ref.needs_review
                and ref.polarity == SamplePolarity.POSITIVE
                and ref.reference_width == frame_w
                and ref.reference_height == frame_h
            ):
                x0 = max(0, ref.x)
                y0 = max(0, ref.y)
                x1 = min(frame_w, ref.x + ref.width)
                y1 = min(frame_h, ref.y + ref.height)
                if x1 > x0 and y1 > y0:
                    return BoundingBox(x=x0, y=y0, width=x1 - x0, height=y1 - y0)
        return None

    @staticmethod
    def _resolve_indicator_region_contextual(
        frame_w: int,
        frame_h: int,
        profile: CalibrationProfile,
        results: dict[str, ElementRecognitionResult],
    ) -> BoundingBox | None:
        base_ind = GameStateDetector._resolve_indicator_region(frame_w, frame_h, profile)
        for ind_eid in ("equipment.indicator_up", "equipment.indicator_down"):
            ind_res = results.get(ind_eid)
            if (
                ind_res is not None
                and ind_res.status == RecognitionStatus.DETECTED
                and ind_res.detected_box is not None
            ):
                return ind_res.detected_box

        # Shift indicator region if parent panel moved relative to its calibrated position
        if base_ind is not None:
            for parent_eid in ("equipment.new_item_panel", "equipment.comparison_dialog"):
                p_res = results.get(parent_eid)
                if (
                    p_res is not None
                    and p_res.status == RecognitionStatus.DETECTED
                    and p_res.detected_box is not None
                    and p_res.calibrated_box is not None
                ):
                    dx = p_res.detected_box.x - p_res.calibrated_box.x
                    dy = p_res.detected_box.y - p_res.calibrated_box.y
                    if dx != 0 or dy != 0:
                        x0 = max(0, min(frame_w - 1, base_ind.x + dx))
                        y0 = max(0, min(frame_h - 1, base_ind.y + dy))
                        w = min(base_ind.width, frame_w - x0)
                        h = min(base_ind.height, frame_h - y0)
                        if w > 0 and h > 0:
                            return BoundingBox(x=x0, y=y0, width=w, height=h)
        return base_ind

    def _apply_contextual_auto_menu_lookup(
        self,
        frame_bgr: np.ndarray,
        profile: CalibrationProfile,
        results: dict[str, ElementRecognitionResult],
        session_id: str,
        frame_id: str,
        window: WindowInfo | None,
    ) -> None:
        """Use detected Auto-forge dialog as parent context for shifted inner controls."""
        dlg_res = results.get("forge.auto_dialog")
        if (
            dlg_res is None
            or dlg_res.status != RecognitionStatus.DETECTED
            or dlg_res.detected_box is None
        ):
            return
        ctx_box = dlg_res.detected_box
        for eid in ("forge.rarity_selector", "forge.hammer_selector", "forge.start_button"):
            cur = results.get(eid)
            if cur is not None and cur.status in (
                RecognitionStatus.DETECTED,
                RecognitionStatus.NOT_CALIBRATED,
                RecognitionStatus.AMBIGUOUS,
            ):
                continue
            cand = self._recognition.recognize_element(
                frame_bgr=frame_bgr,
                profile=profile,
                element_id=eid,
                session_id=session_id,
                frame_id=frame_id,
                window=window,
                context_region=ctx_box,
            )
            if cand.status == RecognitionStatus.DETECTED:
                results[eid] = cand

    def _apply_contextual_comparison_lookup(
        self,
        frame_bgr: np.ndarray,
        profile: CalibrationProfile,
        results: dict[str, ElementRecognitionResult],
        session_id: str,
        frame_id: str,
        window: WindowInfo | None,
    ) -> None:
        """Locate comparison buttons/indicators within dynamic height-expanded panel context."""
        frame_h, frame_w = frame_bgr.shape[:2]
        panel_box: BoundingBox | None = None
        for parent_eid in ("equipment.new_item_panel", "equipment.comparison_dialog"):
            p_res = results.get(parent_eid)
            if (
                p_res is not None
                and p_res.status == RecognitionStatus.DETECTED
                and p_res.detected_box is not None
            ):
                panel_box = p_res.detected_box
                break

        if panel_box is None:
            return

        # Allow vertical growth/shrinkage when equipment has more or fewer attributes
        pad_x = 40
        pad_top = 20
        pad_bottom = max(320, int(frame_h * 0.65))
        x0 = max(0, panel_box.x - pad_x)
        y0 = max(0, panel_box.y - pad_top)
        x1 = min(frame_w, panel_box.x + panel_box.width + pad_x)
        y1 = min(frame_h, panel_box.y + panel_box.height + pad_bottom)
        dynamic_ctx = BoundingBox(x=x0, y=y0, width=max(1, x1 - x0), height=max(1, y1 - y0))

        for eid in (
            "equipment.sell_button",
            "equipment.equip_button",
            "equipment.indicator_up",
            "equipment.indicator_down",
        ):
            cur = results.get(eid)
            if cur is not None and cur.status in (
                RecognitionStatus.DETECTED,
                RecognitionStatus.NOT_CALIBRATED,
                RecognitionStatus.AMBIGUOUS,
            ):
                continue
            cand = self._recognition.recognize_element(
                frame_bgr=frame_bgr,
                profile=profile,
                element_id=eid,
                session_id=session_id,
                frame_id=frame_id,
                window=window,
                context_region=dynamic_ctx,
            )
            if cand.status in (RecognitionStatus.DETECTED, RecognitionStatus.AMBIGUOUS):
                results[eid] = cand

    def _inspect_hammer_state(
        self,
        frame_bgr: np.ndarray,
        profile: CalibrationProfile,
        results: dict[str, ElementRecognitionResult],
        custom_quantity_limit: int | None = None,
    ) -> HammerRecognitionResult:
        frame_h, frame_w = frame_bgr.shape[:2]
        max_det = results.get("forge.hammer_max_button")
        max_detected = max_det is not None and max_det.status == RecognitionStatus.DETECTED

        sel_det = results.get("forge.hammer_selector")
        selector_box = (
            sel_det.detected_box
            if sel_det is not None and sel_det.status == RecognitionStatus.DETECTED
            else None
        )
        opts_det = results.get("forge.hammer_options_region")
        options_box = (
            opts_det.detected_box
            if opts_det is not None and opts_det.status == RecognitionStatus.DETECTED
            else None
        )
        is_open = options_box is not None

        qty_region: BoundingBox | None = None
        op_roi = profile.elements.get("forge.hammer_quantity_region")
        if op_roi is not None and op_roi.width > 0 and op_roi.height > 0:
            qty_region = BoundingBox(
                x=max(0, op_roi.x),
                y=max(0, op_roi.y),
                width=min(frame_w - max(0, op_roi.x), op_roi.width),
                height=min(frame_h - max(0, op_roi.y), op_roi.height),
            )
        else:
            for ref in profile.references.values():
                if (
                    ref.element_id == "forge.hammer_quantity_region"
                    and ref.enabled
                    and not ref.needs_review
                ):
                    qty_region = BoundingBox(
                        x=max(0, ref.x),
                        y=max(0, ref.y),
                        width=min(frame_w - max(0, ref.x), ref.width),
                        height=min(frame_h - max(0, ref.y), ref.height),
                    )
                    break

        options: list[HammerOptionCandidate] = []
        # 1. Check any calibrated custom hammer option templates (forge.hammer_option_<N>)
        for eid, res in results.items():
            if (
                eid.startswith("forge.hammer_option_")
                and res.status == RecognitionStatus.DETECTED
                and res.detected_box is not None
            ):
                b = res.detected_box
                if options_box is not None and not GameStateDetector._boxes_overlap_or_near(
                    b, options_box, margin=24
                ):
                    continue
                crop = frame_bgr[b.y : b.y + b.height, b.x : b.x + b.width]
                status, conf, av_reason = self._hammer_analyzer.classify_slot_availability_detailed(
                    crop
                )
                qty = parse_quantity_from_element_id(eid)
                if qty is None:
                    qty, _ = self._hammer_analyzer.extract_quantity(crop)
                options.append(
                    HammerOptionCandidate(
                        label=f"{qty} martelos" if qty is not None else eid,
                        quantity=qty,
                        box=b,
                        is_available=(status.value == "AVAILABLE"),
                        reason=av_reason,
                        availability=status,
                        confidence=conf,
                    )
                )

        # 2. Fallback to slot segmentation inside open forge.hammer_options_region
        if not options and options_box is not None:
            options = self._hammer_analyzer.analyze_region_slots(frame_bgr, options_box)

        has_blocked = any(not o.is_available for o in options)
        eligible = [
            o
            for o in options
            if o.is_available
            and o.quantity is not None
            and (custom_quantity_limit is None or o.quantity <= custom_quantity_limit)
        ]
        best_opt: HammerOptionCandidate | None = None
        if eligible:
            best_opt = max(eligible, key=lambda o: o.quantity or 0)

        estimated_count: int | None = best_opt.quantity if best_opt is not None else None
        if not is_open:
            read_box = qty_region or selector_box
            if read_box is not None:
                read_crop = frame_bgr[
                    read_box.y : read_box.y + read_box.height,
                    read_box.x : read_box.x + read_box.width,
                ]
                estimated_count, _ = self._hammer_analyzer.extract_quantity(read_crop)

        if is_open:
            reason = (
                f"Lista de martelos aberta ({len(eligible)} disponível(is) com quantidade confirmada, "
                f"{sum(1 for o in options if not o.is_available)} bloqueada(s))."
            )
        elif selector_box is not None:
            reason = (
                f"Seletor de martelos fechado (quantidade lida={estimated_count})."
                if estimated_count is not None
                else "Seletor de martelos fechado (quantidade não lida)."
            )
        elif max_detected:
            reason = "Botão Máximo legado detectado."
        else:
            reason = "Controle de martelos não identificado."

        return HammerRecognitionResult(
            region_used=qty_region or options_box or selector_box,
            max_button_detected=max_detected,
            quantity_region_present=qty_region is not None,
            estimated_count=estimated_count,
            reason=reason,
            selector_box=selector_box,
            options_region_box=options_box,
            is_dropdown_open=is_open,
            options=tuple(options),
            best_available_option=best_opt,
            has_blocked_options=has_blocked,
        )

    @staticmethod
    def _boxes_overlap_or_near(a: BoundingBox, b: BoundingBox, margin: int = 24) -> bool:
        return not (
            (a.x + a.width) < (b.x - margin)
            or a.x > (b.x + b.width + margin)
            or (a.y + a.height) < (b.y - margin)
            or a.y > (b.y + b.height + margin)
        )

    @staticmethod
    def _inspect_rarity_state(
        results: dict[str, ElementRecognitionResult],
        selected_rarity_element_id: str | None,
    ) -> RarityRecognitionResult:
        sel_res = results.get("forge.rarity_selector")
        opts_res = results.get("forge.rarity_options_region")
        selector_box = (
            sel_res.detected_box
            if sel_res is not None and sel_res.status == RecognitionStatus.DETECTED
            else None
        )
        opts_box = (
            opts_res.detected_box
            if opts_res is not None and opts_res.status == RecognitionStatus.DETECTED
            else None
        )
        detected_rarities = [
            (eid, r.detected_box)
            for eid, r in results.items()
            if eid.startswith("rarity.")
            and r.status == RecognitionStatus.DETECTED
            and r.detected_box is not None
        ]
        # Z7-03: Never infer open dropdown from global rarity detections without spatial alignment
        stacked_below = [
            (eid, db)
            for eid, db in detected_rarities
            if selector_box is not None
            and db.y >= selector_box.y + selector_box.height - 6
            and abs(db.x - selector_box.x) <= max(selector_box.width, 160)
        ]
        is_open = opts_box is not None or len(stacked_below) >= 2
        if (
            not is_open
            and selector_box is not None
            and selected_rarity_element_id
            and (desired_cand := results.get(selected_rarity_element_id)) is not None
            and desired_cand.status == RecognitionStatus.DETECTED
            and desired_cand.detected_box is not None
        ):
            db = desired_cand.detected_box
            if db.y > selector_box.y + selector_box.height - 4 and abs(
                db.x - selector_box.x
            ) <= max(selector_box.width, 160):
                is_open = True

        if not selected_rarity_element_id:
            if is_open:
                return RarityRecognitionResult(
                    state=RaritySelectorState.SELECTOR_OPEN,
                    desired_rarity_id=None,
                    desired_rarity_label="Nenhuma",
                    selector_box=selector_box,
                    reason="Seletor de raridade aberto (nenhuma raridade configurada).",
                )
            if selector_box is not None:
                return RarityRecognitionResult(
                    state=RaritySelectorState.SELECTOR_CLOSED,
                    desired_rarity_id=None,
                    desired_rarity_label="Nenhuma",
                    selector_box=selector_box,
                    reason="Seletor de raridade fechado (nenhuma raridade configurada).",
                )
            return RarityRecognitionResult(
                state=RaritySelectorState.UNKNOWN,
                desired_rarity_id=None,
                desired_rarity_label="Nenhuma",
                reason="Estado do seletor de raridade não identificado.",
            )

        label = RARITY_LABELS_PT.get(selected_rarity_element_id, selected_rarity_element_id)
        desired_res = results.get(selected_rarity_element_id)
        if (
            desired_res is not None
            and desired_res.status == RecognitionStatus.DETECTED
            and desired_res.detected_box is not None
        ):
            d_box = desired_res.detected_box
            if is_open:
                if opts_box is not None and not GameStateDetector._boxes_overlap_or_near(
                    d_box, opts_box, margin=24
                ):
                    return RarityRecognitionResult(
                        state=RaritySelectorState.INCONCLUSIVE,
                        desired_rarity_id=selected_rarity_element_id,
                        desired_rarity_label=label,
                        selector_box=selector_box,
                        reason=f"Raridade '{label}' detectada fora da região de opções do seletor.",
                    )
                return RarityRecognitionResult(
                    state=RaritySelectorState.DESIRED_AVAILABLE,
                    desired_rarity_id=selected_rarity_element_id,
                    desired_rarity_label=label,
                    selector_box=selector_box,
                    option_box=d_box,
                    reason=f"Opção '{label}' disponível no seletor aberto.",
                )
            if selector_box is None:
                return RarityRecognitionResult(
                    state=RaritySelectorState.INCONCLUSIVE,
                    desired_rarity_id=selected_rarity_element_id,
                    desired_rarity_label=label,
                    reason=f"Campo fechado do seletor de raridade não localizado; '{label}' não confirmada.",
                )
            if not GameStateDetector._boxes_overlap_or_near(d_box, selector_box, margin=24):
                return RarityRecognitionResult(
                    state=RaritySelectorState.INCONCLUSIVE,
                    desired_rarity_id=selected_rarity_element_id,
                    desired_rarity_label=label,
                    selector_box=selector_box,
                    reason=f"Raridade '{label}' detectada fora do seletor fechado; seleção não confirmada.",
                )
            return RarityRecognitionResult(
                state=RaritySelectorState.DESIRED_SELECTED,
                desired_rarity_id=selected_rarity_element_id,
                desired_rarity_label=label,
                selector_box=selector_box,
                option_box=d_box,
                reason=f"Raridade '{label}' já selecionada no seletor.",
            )

        if is_open:
            return RarityRecognitionResult(
                state=RaritySelectorState.DESIRED_NOT_FOUND,
                desired_rarity_id=selected_rarity_element_id,
                desired_rarity_label=label,
                selector_box=selector_box,
                reason=f"Seletor aberto, mas raridade '{label}' não foi localizada ({desired_res.status.value if desired_res else 'NOT_CALIBRATED'}).",
            )

        if selector_box is not None:
            return RarityRecognitionResult(
                state=RaritySelectorState.SELECTOR_CLOSED,
                desired_rarity_id=selected_rarity_element_id,
                desired_rarity_label=label,
                selector_box=selector_box,
                reason=f"Seletor de raridade fechado; '{label}' ainda não confirmada.",
            )

        return RarityRecognitionResult(
            state=RaritySelectorState.INCONCLUSIVE,
            desired_rarity_id=selected_rarity_element_id,
            desired_rarity_label=label,
            reason=f"Não foi possível identificar o seletor nem a raridade '{label}'.",
        )

    def _apply_contextual_rarity_lookup(
        self,
        frame_bgr: np.ndarray,
        profile: CalibrationProfile,
        results: dict[str, ElementRecognitionResult],
        selected_rarity_element_id: str | None,
        session_id: str,
        frame_id: str,
        window: WindowInfo | None,
    ) -> None:
        """Re-search desired rarity inside its active context (open list vs closed selector)."""
        if not selected_rarity_element_id:
            return
        frame_h, frame_w = frame_bgr.shape[:2]
        sel_res = results.get("forge.rarity_selector")
        opts_res = results.get("forge.rarity_options_region")
        selector_box = (
            sel_res.detected_box
            if sel_res is not None
            and sel_res.status == RecognitionStatus.DETECTED
            and sel_res.detected_box is not None
            else None
        )
        opts_box = (
            opts_res.detected_box
            if opts_res is not None
            and opts_res.status == RecognitionStatus.DETECTED
            and opts_res.detected_box is not None
            else None
        )

        cur_res = results.get(selected_rarity_element_id)
        cur_box = (
            cur_res.detected_box
            if cur_res is not None
            and cur_res.status == RecognitionStatus.DETECTED
            and cur_res.detected_box is not None
            else None
        )

        # Context A: Open dropdown list -> search exclusively within options region
        if opts_box is not None:
            if cur_box is not None and self._boxes_overlap_or_near(cur_box, opts_box, margin=12):
                return
            pad = 6
            search_box = BoundingBox(
                x=max(0, opts_box.x - pad),
                y=max(0, opts_box.y - pad),
                width=min(frame_w - max(0, opts_box.x - pad), opts_box.width + pad * 2),
                height=min(frame_h - max(0, opts_box.y - pad), opts_box.height + pad * 2),
            )
            ctx_res = self._recognition.recognize_element(
                frame_bgr=frame_bgr,
                profile=profile,
                element_id=selected_rarity_element_id,
                session_id=session_id,
                frame_id=frame_id,
                window=window,
                search_region_override=search_box,
            )
            if (
                ctx_res.status == RecognitionStatus.DETECTED
                and ctx_res.detected_box is not None
                and self._boxes_overlap_or_near(ctx_res.detected_box, opts_box, margin=24)
            ):
                results[selected_rarity_element_id] = ctx_res
            return

        # Context B: Closed selector -> search exclusively within selector field
        if selector_box is not None:
            if cur_box is not None and self._boxes_overlap_or_near(
                cur_box, selector_box, margin=12
            ):
                return
            pad = 8
            search_box = BoundingBox(
                x=max(0, selector_box.x - pad),
                y=max(0, selector_box.y - pad),
                width=min(frame_w - max(0, selector_box.x - pad), selector_box.width + pad * 2),
                height=min(frame_h - max(0, selector_box.y - pad), selector_box.height + pad * 2),
            )
            ctx_res = self._recognition.recognize_element(
                frame_bgr=frame_bgr,
                profile=profile,
                element_id=selected_rarity_element_id,
                session_id=session_id,
                frame_id=frame_id,
                window=window,
                search_region_override=search_box,
            )
            if (
                ctx_res.status == RecognitionStatus.DETECTED
                and ctx_res.detected_box is not None
                and self._boxes_overlap_or_near(ctx_res.detected_box, selector_box, margin=24)
            ):
                results[selected_rarity_element_id] = ctx_res

    def detect_state(
        self,
        frame_bgr: np.ndarray,
        profile: CalibrationProfile,
        session_id: str = "",
        frame_id: str = "",
        window: WindowInfo | None = None,
        selected_rarity_element_id: str | None = None,
        is_offline: bool = False,
    ) -> GameStateSnapshot:
        t0 = time.perf_counter()
        if frame_bgr is None or frame_bgr.size == 0:
            return GameStateSnapshot(
                state=GameScreenState.UNKNOWN,
                reason="Frame vazio ou indisponível.",
                session_id=session_id,
                frame_id=frame_id,
                frame_width=0,
                frame_height=0,
                is_compatible=False,
                compatibility_status=CompatibilityStatus.UNKNOWN.value,
                is_offline=is_offline,
                duration_ms=(time.perf_counter() - t0) * 1000.0,
            )

        frame_h, frame_w = frame_bgr.shape[:2]
        compat_status = CompatibilityStatus.UNKNOWN.value

        if window is not None:
            compat = validate_profile_compatibility(profile, window)
            compat_status = compat.status.value
            if compat.status in (
                CompatibilityStatus.INCOMPATIBLE,
                CompatibilityStatus.REVIEW_REQUIRED,
            ):
                return GameStateSnapshot(
                    state=GameScreenState.INCOMPATIBLE_STATE,
                    reason="; ".join(compat.reasons or compat.warnings),
                    session_id=session_id,
                    frame_id=frame_id,
                    frame_width=frame_w,
                    frame_height=frame_h,
                    is_compatible=False,
                    compatibility_status=compat_status,
                    is_offline=is_offline,
                    duration_ms=(time.perf_counter() - t0) * 1000.0,
                )

        if (
            profile.client_width > 0
            and profile.client_height > 0
            and (frame_w != profile.client_width or frame_h != profile.client_height)
        ):
            return GameStateSnapshot(
                state=GameScreenState.INCOMPATIBLE_STATE,
                reason=(
                    f"Resolução do frame ({frame_w}x{frame_h}) diverge do perfil "
                    f"({profile.client_width}x{profile.client_height})."
                ),
                session_id=session_id,
                frame_id=frame_id,
                frame_width=frame_w,
                frame_height=frame_h,
                is_compatible=False,
                compatibility_status=CompatibilityStatus.REVIEW_REQUIRED.value,
                is_offline=is_offline,
                duration_ms=(time.perf_counter() - t0) * 1000.0,
            )

        if window is None:
            compat_status = CompatibilityStatus.COMPATIBLE.value

        elements_to_inspect = list(STATE_INSPECTION_ELEMENTS)
        if selected_rarity_element_id and selected_rarity_element_id not in elements_to_inspect:
            elements_to_inspect.append(selected_rarity_element_id)
        for ref in profile.references.values():
            if (
                ref.element_id.startswith("forge.hammer_option_")
                or ref.element_id.startswith("rarity.")
            ) and ref.element_id not in elements_to_inspect:
                elements_to_inspect.append(ref.element_id)

        results = self._recognition.recognize_elements(
            frame_bgr=frame_bgr,
            profile=profile,
            element_ids=elements_to_inspect,
            session_id=session_id,
            frame_id=frame_id,
            window=window,
        )
        self._apply_contextual_auto_menu_lookup(
            frame_bgr=frame_bgr,
            profile=profile,
            results=results,
            session_id=session_id,
            frame_id=frame_id,
            window=window,
        )
        self._apply_contextual_comparison_lookup(
            frame_bgr=frame_bgr,
            profile=profile,
            results=results,
            session_id=session_id,
            frame_id=frame_id,
            window=window,
        )
        self._apply_contextual_rarity_lookup(
            frame_bgr=frame_bgr,
            profile=profile,
            results=results,
            selected_rarity_element_id=selected_rarity_element_id,
            session_id=session_id,
            frame_id=frame_id,
            window=window,
        )

        # Priority 1: Blocking / special states
        if self._is_detected(results, "state.error_dialog"):
            return GameStateSnapshot(
                state=GameScreenState.ERROR_DIALOG,
                reason="Diálogo de erro detectado.",
                session_id=session_id,
                frame_id=frame_id,
                frame_width=frame_w,
                frame_height=frame_h,
                element_results=results,
                compatibility_status=compat_status,
                is_offline=is_offline,
                duration_ms=(time.perf_counter() - t0) * 1000.0,
            )

        if self._is_detected(results, "state.confirmation_dialog"):
            return GameStateSnapshot(
                state=GameScreenState.CONFIRMATION_DIALOG,
                reason="Diálogo de confirmação detectado.",
                session_id=session_id,
                frame_id=frame_id,
                frame_width=frame_w,
                frame_height=frame_h,
                element_results=results,
                compatibility_status=compat_status,
                is_offline=is_offline,
                duration_ms=(time.perf_counter() - t0) * 1000.0,
            )

        if self._is_detected(results, "state.loading"):
            return GameStateSnapshot(
                state=GameScreenState.LOADING,
                reason="Tela de carregamento detectada.",
                session_id=session_id,
                frame_id=frame_id,
                frame_width=frame_w,
                frame_height=frame_h,
                element_results=results,
                compatibility_status=compat_status,
                is_offline=is_offline,
                duration_ms=(time.perf_counter() - t0) * 1000.0,
            )

        # Priority 2: Equipment comparison & Equipment found (MUST precede NO_RESOURCES!)
        comp_active = (
            self._is_detected(results, "equipment.comparison_dialog")
            or self._is_detected(results, "equipment.new_item_panel")
            or (
                self._is_detected(results, "equipment.equip_button")
                and self._is_detected(results, "equipment.sell_button")
            )
            or (
                (
                    self._is_detected(results, "equipment.indicator_up")
                    or self._is_detected(results, "equipment.indicator_down")
                )
                and (
                    self._is_detected(results, "equipment.equip_button")
                    or self._is_detected(results, "equipment.sell_button")
                )
            )
        )
        if comp_active:
            ind_region = self._resolve_indicator_region_contextual(
                frame_w, frame_h, profile, results
            )
            ind_crop = (
                frame_bgr[
                    ind_region.y : ind_region.y + ind_region.height,
                    ind_region.x : ind_region.x + ind_region.width,
                ]
                if ind_region is not None
                else None
            )
            up_res = results.get("equipment.indicator_up")
            down_res = results.get("equipment.indicator_down")
            indicator: IndicatorAnalysisResult = self._color.analyze_indicator(
                roi_bgr=ind_crop,
                region_used=ind_region,
                up_score=up_res.score if up_res is not None else 0.0,
                down_score=down_res.score if down_res is not None else 0.0,
                comparison_context_active=True,
                up_status=up_res.status if up_res is not None else None,
                down_status=down_res.status if down_res is not None else None,
            )
            return GameStateSnapshot(
                state=GameScreenState.EQUIPMENT_COMPARISON,
                reason=f"Comparação de equipamento ativa ({indicator.classification.value}).",
                session_id=session_id,
                frame_id=frame_id,
                frame_width=frame_w,
                frame_height=frame_h,
                element_results=results,
                indicator_result=indicator,
                compatibility_status=compat_status,
                is_offline=is_offline,
                duration_ms=(time.perf_counter() - t0) * 1000.0,
            )

        if self._is_detected(results, "equipment.result_item"):
            return GameStateSnapshot(
                state=GameScreenState.EQUIPMENT_FOUND,
                reason="Equipamento encontrado aguardando abertura.",
                session_id=session_id,
                frame_id=frame_id,
                frame_width=frame_w,
                frame_height=frame_h,
                element_results=results,
                compatibility_status=compat_status,
                is_offline=is_offline,
                duration_ms=(time.perf_counter() - t0) * 1000.0,
            )

        # Priority 3: Explicit no-resources state (only when no equipment flow is active)
        if self._is_detected(results, "state.no_resources"):
            return GameStateSnapshot(
                state=GameScreenState.NO_RESOURCES,
                reason="Indicador de ausência de recursos (martelos) detectado.",
                session_id=session_id,
                frame_id=frame_id,
                frame_width=frame_w,
                frame_height=frame_h,
                element_results=results,
                compatibility_status=compat_status,
                is_offline=is_offline,
                duration_ms=(time.perf_counter() - t0) * 1000.0,
            )

        # Priority 4: Auto-forge menu (multi-evidence)
        auto_internal_hits = sum(
            1
            for eid in (
                "forge.start_button",
                "forge.rarity_selector",
                "forge.hammer_selector",
                "forge.rarity_options_region",
                "forge.hammer_options_region",
            )
            if self._is_detected(results, eid)
        )
        if self._is_detected(results, "forge.auto_dialog") or auto_internal_hits >= 2:
            hammer_res = self._inspect_hammer_state(frame_bgr, profile, results)
            rarity_res = self._inspect_rarity_state(results, selected_rarity_element_id)
            return GameStateSnapshot(
                state=GameScreenState.AUTO_FORGE_MENU,
                reason=f"Menu de forja automática aberto ({rarity_res.state.value}).",
                session_id=session_id,
                frame_id=frame_id,
                frame_width=frame_w,
                frame_height=frame_h,
                element_results=results,
                hammer_result=hammer_res,
                rarity_result=rarity_res,
                compatibility_status=compat_status,
                is_offline=is_offline,
                duration_ms=(time.perf_counter() - t0) * 1000.0,
            )

        # Priority 5: Forge idle
        if self._is_detected(results, "forge.auto_button"):
            return GameStateSnapshot(
                state=GameScreenState.FORGE_IDLE,
                reason="Tela principal da forja detectada (botão Auto visível).",
                session_id=session_id,
                frame_id=frame_id,
                frame_width=frame_w,
                frame_height=frame_h,
                element_results=results,
                compatibility_status=compat_status,
                is_offline=is_offline,
                duration_ms=(time.perf_counter() - t0) * 1000.0,
            )

        return GameStateSnapshot(
            state=GameScreenState.UNKNOWN,
            reason="Nenhum estado conhecido da forja foi identificado com segurança.",
            session_id=session_id,
            frame_id=frame_id,
            frame_width=frame_w,
            frame_height=frame_h,
            element_results=results,
            compatibility_status=compat_status,
            is_offline=is_offline,
            duration_ms=(time.perf_counter() - t0) * 1000.0,
        )
