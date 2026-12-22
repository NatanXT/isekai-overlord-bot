"""Guided step-by-step calibration wizard (R0.1.0-I / R0.1.0-Z.1)."""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from isekai_bot.vision.calibration.catalog import ElementCatalog
from isekai_bot.vision.calibration.models import (
    CalibrationProfile,
    ElementReference,
    SamplePolarity,
)

FEATURE_ELEMENT_REQUIREMENTS: dict[str, tuple[str, ...]] = {
    "Abrir Auto": ("forge.auto_button", "forge.auto_dialog"),
    "Configurar raridade": (
        "forge.rarity_selector",
        "forge.rarity_options_region",
        "rarity.legendary",
    ),
    "Configurar martelos": (
        "forge.hammer_selector",
        "forge.hammer_options_region",
        "forge.hammer_quantity_region",
    ),
    "Iniciar forja": ("forge.start_button",),
    "Avaliar equipamentos": (
        "equipment.result_item",
        "equipment.comparison_dialog",
        "equipment.comparison_indicator_region",
        "equipment.indicator_up",
        "equipment.indicator_down",
        "equipment.equip_button",
        "equipment.sell_button",
    ),
}

SCREEN_INSTRUCTIONS_PT: dict[str, str] = {
    "forge.auto_button": "Abra a tela principal da forja e selecione o botão Auto.",
    "forge.auto_dialog": "Abra o menu Auto e selecione uma área estável do cabeçalho/moldura.",
    "forge.rarity_selector": "Com o menu Auto aberto e a lista fechada, selecione o campo de raridade.",
    "forge.rarity_options_region": "Abra a lista de raridades e selecione toda a caixa de opções.",
    "rarity.legendary": "Com a lista de raridades aberta, selecione a opção Lendário.",
    "rarity.mythic": "Com a lista de raridades aberta, selecione a opção Mítico.",
    "rarity.sacred": "Com a lista de raridades aberta, selecione a opção Sagrado.",
    "forge.hammer_selector": "Com o menu Auto aberto e a lista fechada, selecione o campo de martelos.",
    "forge.hammer_options_region": "Abra a lista de martelos e selecione toda a caixa de opções.",
    "forge.hammer_quantity_region": "Com a lista de martelos fechada, selecione a região numérica da quantidade selecionada.",
    "forge.start_button": "Com o menu Auto aberto, selecione o botão Iniciar.",
    "equipment.result_item": "Quando um equipamento aparecer na tela, selecione o ícone/card obtido.",
    "equipment.comparison_dialog": "Abra a comparação do equipamento e selecione um trecho estável do diálogo.",
    "equipment.comparison_indicator_region": "Na comparação, selecione a região à direita do nome onde aparece a seta.",
    "equipment.indicator_up": "Na comparação, selecione a seta verde para cima.",
    "equipment.indicator_down": "Na comparação, selecione a seta vermelha para baixo.",
    "equipment.equip_button": "Na comparação, selecione o botão Equipar.",
    "equipment.sell_button": "Na comparação, selecione o botão Vender.",
}


@dataclass(frozen=True, slots=True)
class GuidedStep:
    """Next uncalibrated or invalid element with user-friendly PT-BR guidance."""

    feature_name: str
    element_id: str
    display_name_pt: str
    instruction_pt: str
    remaining_count: int
    total_count: int
    reason_pt: str = "Referência ausente."


class GuidedCalibrationWizard:
    """Identifies missing or invalid references per feature while reusing valid ones."""

    def __init__(
        self,
        catalog: ElementCatalog | None = None,
        templates_dir: Path | None = None,
    ) -> None:
        self._catalog = catalog or ElementCatalog()
        self._templates_dir = templates_dir

    def requirements_for_feature(
        self,
        feature_name: str,
        desired_rarity_id: str | None = None,
        equipment_policy: str | None = None,
    ) -> tuple[str, ...]:
        if feature_name == "Configurar raridade":
            base = ("forge.rarity_selector", "forge.rarity_options_region")
            if desired_rarity_id == "":
                return base
            rarity_el = desired_rarity_id or "rarity.legendary"
            return (*base, rarity_el)
        if feature_name == "Avaliar equipamentos" and equipment_policy is not None:
            pol = str(equipment_policy)
            if pol == "OBSERVE_ONLY":
                return ("equipment.result_item",)
            base_eq = (
                "equipment.result_item",
                "equipment.comparison_dialog",
                "equipment.comparison_indicator_region",
            )
            if pol == "RECOMMEND_ONLY":
                return base_eq
            if pol == "AUTO_EQUIP":
                return (*base_eq, "equipment.indicator_up", "equipment.equip_button")
            if pol == "AUTO_SELL":
                return (*base_eq, "equipment.indicator_down", "equipment.sell_button")
        return FEATURE_ELEMENT_REQUIREMENTS.get(feature_name, ())

    def _is_reference_valid(self, ref: ElementReference, profile_id: str) -> bool:
        if (
            ref.profile_id != profile_id
            or not ref.enabled
            or ref.needs_review
            or ref.polarity != SamplePolarity.POSITIVE
            or ref.width <= 0
            or ref.height <= 0
        ):
            return False
        if self._templates_dir is not None:
            png_path = (self._templates_dir / ref.template_rel_path).resolve()
            if not png_path.is_file():
                return False
            if ref.template_sha256:
                actual_sha = hashlib.sha256(png_path.read_bytes()).hexdigest()
                if actual_sha != ref.template_sha256:
                    return False
        return True

    def missing_for_feature(
        self,
        profile: CalibrationProfile | None,
        feature_name: str,
        desired_rarity_id: str | None = None,
        equipment_policy: str | None = None,
    ) -> list[str]:
        reqs = self.requirements_for_feature(
            feature_name, desired_rarity_id=desired_rarity_id, equipment_policy=equipment_policy
        )
        if profile is None:
            return list(reqs)
        missing: list[str] = []
        for eid in reqs:
            has_valid = any(
                r.element_id == eid and self._is_reference_valid(r, profile.profile_id)
                for r in profile.references.values()
            )
            if not has_valid:
                missing.append(eid)
        return missing

    def next_step(
        self,
        profile: CalibrationProfile | None,
        feature_name: str | None = None,
        desired_rarity_id: str | None = None,
        equipment_policy: str | None = None,
    ) -> GuidedStep | None:
        features = (
            (feature_name,)
            if feature_name is not None
            else tuple(FEATURE_ELEMENT_REQUIREMENTS.keys())
        )
        for feat in features:
            reqs = self.requirements_for_feature(
                feat, desired_rarity_id=desired_rarity_id, equipment_policy=equipment_policy
            )
            missing = self.missing_for_feature(
                profile,
                feat,
                desired_rarity_id=desired_rarity_id,
                equipment_policy=equipment_policy,
            )
            if not missing:
                continue
            eid = missing[0]
            elem = self._catalog.get(eid)
            has_any_ref = profile is not None and any(
                r.element_id == eid for r in profile.references.values()
            )
            reason = (
                "Referência existente inválida, desativada, marcada para revisão ou com arquivo ausente."
                if has_any_ref
                else "Referência ausente neste perfil."
            )
            return GuidedStep(
                feature_name=feat,
                element_id=eid,
                display_name_pt=elem.display_name_pt if elem else eid,
                instruction_pt=SCREEN_INSTRUCTIONS_PT.get(
                    eid, elem.description_pt if elem else "Selecione a região do elemento."
                ),
                remaining_count=len(missing),
                total_count=len(reqs),
                reason_pt=reason,
            )
        return None

    def summarize_features(
        self,
        profile: CalibrationProfile | None,
        desired_rarity_id: str | None = None,
    ) -> dict[str, bool]:
        return {
            feat: len(self.missing_for_feature(profile, feat, desired_rarity_id=desired_rarity_id))
            == 0
            for feat in FEATURE_ELEMENT_REQUIREMENTS
        }


class JourneyStepState(StrEnum):
    """Explicit per-step status in the 12-step guided calibration journey."""

    NOT_STARTED = "NOT_STARTED"
    CAPTURED = "CAPTURED"
    PENDING_REVIEW = "PENDING_REVIEW"
    SAVED = "SAVED"
    RECOGNIZED = "RECOGNIZED"
    NEEDS_RECAPTURE = "NEEDS_RECAPTURE"
    INCOMPATIBLE = "INCOMPATIBLE"
    SKIPPED = "SKIPPED"


JOURNEY_STATE_LABELS_PT: dict[JourneyStepState, str] = {
    JourneyStepState.NOT_STARTED: "Não iniciado",
    JourneyStepState.CAPTURED: "Captura realizada",
    JourneyStepState.PENDING_REVIEW: "Referência pendente de revisão",
    JourneyStepState.SAVED: "Referência salva",
    JourneyStepState.RECOGNIZED: "Reconhecimento confirmado",
    JourneyStepState.NEEDS_RECAPTURE: "Pendente de nova captura",
    JourneyStepState.INCOMPATIBLE: "Incompatível",
    JourneyStepState.SKIPPED: "Pulado temporariamente",
}


@dataclass(frozen=True, slots=True)
class JourneyStep:
    """Definition of one guided step in the 12-step calibration journey."""

    index: int
    step_id: str
    title_pt: str
    element_id: str
    extra_element_ids: tuple[str, ...]
    instruction_pt: str
    capture_group: str
    reusable_from: tuple[str, ...] = ()
    optional_for_auto: bool = True
    skippable: bool = True


GUIDED_JOURNEY_STEPS: tuple[JourneyStep, ...] = (
    JourneyStep(
        1,
        "step_auto_button",
        "Etapa 1 — Botão Auto",
        "forge.auto_button",
        (),
        "Deixe o jogo na tela principal, com a janela Auto fechada. Mostre o botão Auto.",
        "main_screen",
        optional_for_auto=False,
        skippable=False,
    ),
    JourneyStep(
        2,
        "step_auto_dialog",
        "Etapa 2 — Janela Auto",
        "forge.auto_dialog",
        (),
        "Clique no botão Auto dentro do jogo e deixe a janela aberta.",
        "auto_menu",
        optional_for_auto=False,
        skippable=False,
    ),
    JourneyStep(
        3,
        "step_rarity_selector",
        "Etapa 3 — Seletor de raridade",
        "forge.rarity_selector",
        (),
        "Mantenha a janela Auto aberta e a lista de raridades fechada.",
        "auto_menu",
        reusable_from=("auto_menu",),
    ),
    JourneyStep(
        4,
        "step_rarity_list",
        "Etapa 4 — Lista de raridades",
        "forge.rarity_options_region",
        ("rarity.legendary", "rarity.mythic", "rarity.sacred"),
        "Clique no seletor de raridade dentro do jogo e deixe todas as opções visíveis.",
        "rarity_list",
    ),
    JourneyStep(
        5,
        "step_hammer_selector",
        "Etapa 5 — Seletor de martelos",
        "forge.hammer_selector",
        ("forge.hammer_quantity_region",),
        "Feche a lista de raridades e mostre o controle de quantidade de martelos.",
        "auto_menu",
        reusable_from=("auto_menu",),
    ),
    JourneyStep(
        6,
        "step_hammer_list",
        "Etapa 6 — Lista de martelos",
        "forge.hammer_options_region",
        (),
        "Clique no seletor de quantidade de martelos e deixe a lista aberta.",
        "hammer_list",
    ),
    JourneyStep(
        7,
        "step_start_button",
        "Etapa 7 — Botão Iniciar",
        "forge.start_button",
        (),
        "Feche a lista de martelos e mostre o botão Iniciar. Não pressione o botão.",
        "auto_menu",
        reusable_from=("auto_menu",),
    ),
    JourneyStep(
        8,
        "step_equipment_found",
        "Etapa 8 — Equipamento encontrado",
        "equipment.result_item",
        (),
        "Quando surgir um novo equipamento durante uma partida, mostre essa tela.",
        "equipment_found",
    ),
    JourneyStep(
        9,
        "step_equipment_comparison",
        "Etapa 9 — Comparação de equipamentos",
        "equipment.comparison_dialog",
        ("equipment.comparison_indicator_region",),
        "Abra manualmente a comparação de um equipamento e deixe a janela visível.",
        "equipment_comparison",
    ),
    JourneyStep(
        10,
        "step_indicator_up",
        "Etapa 10 — Indicador verde",
        "equipment.indicator_up",
        (),
        "Quando encontrar um equipamento melhor, mostre a seta verde ao lado do nome do novo equipamento.",
        "equipment_comparison",
        reusable_from=("equipment_comparison",),
    ),
    JourneyStep(
        11,
        "step_indicator_down",
        "Etapa 11 — Indicador vermelho",
        "equipment.indicator_down",
        (),
        "Quando encontrar um equipamento inferior, mostre a seta vermelha ao lado do nome do novo equipamento.",
        "equipment_comparison",
        reusable_from=("equipment_comparison",),
    ),
    JourneyStep(
        12,
        "step_equip_sell_buttons",
        "Etapa 12 — Botões Equipar e Vender",
        "equipment.equip_button",
        ("equipment.sell_button",),
        "Mostre a tela de comparação com os botões Equipar e Vender visíveis. Não pressione os botões.",
        "equipment_comparison",
        reusable_from=("equipment_comparison",),
    ),
)

# Z.7: 7-screen grouped quick calibration (1 capture per distinct game screen)
QUICK_SCREEN_STEPS: tuple[JourneyStep, ...] = (
    JourneyStep(
        1,
        "screen_main",
        "Tela 1 — Tela principal",
        "forge.auto_button",
        (),
        "Deixe o jogo na tela principal e mostre o botão Auto.",
        "main_screen",
        optional_for_auto=False,
        skippable=False,
    ),
    JourneyStep(
        2,
        "screen_auto_menu",
        "Tela 2 — Menu Auto",
        "forge.auto_dialog",
        (
            "forge.rarity_selector",
            "forge.hammer_selector",
            "forge.hammer_quantity_region",
            "forge.start_button",
        ),
        "Abra o menu Auto dentro do jogo. Marque todos os controles na mesma captura.",
        "auto_menu",
        optional_for_auto=False,
        skippable=False,
    ),
    JourneyStep(
        3,
        "screen_rarity_list",
        "Tela 3 — Lista de raridades",
        "forge.rarity_options_region",
        ("rarity.legendary", "rarity.mythic", "rarity.sacred"),
        "Abra a lista de raridades e deixe as opções visíveis.",
        "rarity_list",
        optional_for_auto=True,
        skippable=True,
    ),
    JourneyStep(
        4,
        "screen_hammer_list",
        "Tela 4 — Lista de martelos",
        "forge.hammer_options_region",
        (),
        "Abra a lista de quantidades de martelos.",
        "hammer_list",
        optional_for_auto=True,
        skippable=True,
    ),
    JourneyStep(
        5,
        "screen_equipment_found",
        "Tela 5 — Equipamento encontrado",
        "equipment.result_item",
        (),
        "Mostre a tela quando um equipamento novo aparecer.",
        "equipment_found",
        optional_for_auto=True,
        skippable=True,
    ),
    JourneyStep(
        6,
        "screen_equipment_better",
        "Tela 6 — Equipamento melhor",
        "equipment.comparison_dialog",
        (
            "equipment.comparison_indicator_region",
            "equipment.indicator_up",
            "equipment.equip_button",
            "equipment.sell_button",
        ),
        "Mostre um equipamento que apresenta a seta verde para cima.",
        "equipment_comparison",
        optional_for_auto=True,
        skippable=True,
    ),
    JourneyStep(
        7,
        "screen_equipment_worse",
        "Tela 7 — Equipamento inferior",
        "equipment.indicator_down",
        (),
        "Mostre um equipamento que apresenta a seta vermelha para baixo.",
        "equipment_comparison",
        reusable_from=("equipment_comparison",),
        optional_for_auto=True,
        skippable=True,
    ),
)


@dataclass(frozen=True, slots=True)
class ProfileFeatureReadiness:
    """Per-capability readiness summary for a calibration profile."""

    open_auto: bool
    rarity: bool
    hammers: bool
    forge: bool
    observe_equipment: bool
    equip: bool
    sell: bool
    continuous: bool


class GuidedJourneyManager:
    """Tracks, persists, and resumes per-profile guided calibration progress."""

    def __init__(
        self,
        progress_file: Path | None = None,
        catalog: ElementCatalog | None = None,
        templates_dir: Path | None = None,
        steps: tuple[JourneyStep, ...] = QUICK_SCREEN_STEPS,
    ) -> None:
        self._progress_file = progress_file
        self._wizard = GuidedCalibrationWizard(catalog=catalog, templates_dir=templates_dir)
        self._steps = steps
        self._data: dict[str, dict[str, object]] = self._load()

    def _load(self) -> dict[str, dict[str, object]]:
        if self._progress_file is None or not self._progress_file.is_file():
            return {}
        try:
            raw = json.loads(self._progress_file.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                return {str(k): v for k, v in raw.items() if isinstance(v, dict)}
        except Exception:
            return {}
        return {}

    def _save(self) -> None:
        if self._progress_file is None:
            return
        self._progress_file.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._progress_file.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._data, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self._progress_file)

    def get_last_step_index(self, profile_id: str) -> int:
        entry = self._data.get(profile_id, {})
        idx = entry.get("last_step_index", 0)
        try:
            val = int(idx)  # type: ignore[arg-type]
            return max(0, min(len(self._steps) - 1, val))
        except (TypeError, ValueError):
            return 0

    def set_last_step_index(self, profile_id: str, index: int) -> None:
        if not profile_id:
            return
        entry = self._data.setdefault(profile_id, {})
        entry["last_step_index"] = max(0, min(len(self._steps) - 1, index))
        self._save()

    def mark_skipped(self, profile_id: str, step_id: str, skipped: bool = True) -> None:
        if not profile_id:
            return
        entry = self._data.setdefault(profile_id, {})
        raw_skipped = entry.get("skipped_steps", [])
        skipped_set = {str(x) for x in raw_skipped} if isinstance(raw_skipped, list) else set()
        if skipped:
            skipped_set.add(step_id)
        else:
            skipped_set.discard(step_id)
        entry["skipped_steps"] = sorted(skipped_set)
        self._save()

    def is_skipped(self, profile_id: str, step_id: str) -> bool:
        entry = self._data.get(profile_id, {})
        raw_skipped = entry.get("skipped_steps", [])
        return isinstance(raw_skipped, list) and step_id in raw_skipped

    def mark_recognized(self, profile_id: str, element_id: str, recognized: bool = True) -> None:
        if not profile_id:
            return
        entry = self._data.setdefault(profile_id, {})
        raw_rec = entry.get("recognized_elements", [])
        rec_set = {str(x) for x in raw_rec} if isinstance(raw_rec, list) else set()
        if recognized:
            rec_set.add(element_id)
        else:
            rec_set.discard(element_id)
        entry["recognized_elements"] = sorted(rec_set)
        self._save()

    @staticmethod
    def all_element_ids(step: JourneyStep) -> tuple[str, ...]:
        return (step.element_id, *step.extra_element_ids)

    def missing_elements_for_step(
        self,
        profile: CalibrationProfile | None,
        step: JourneyStep,
    ) -> list[str]:
        all_ids = self.all_element_ids(step)
        if profile is None:
            return list(all_ids)
        missing: list[str] = []
        for eid in all_ids:
            refs = [r for r in profile.references.values() if r.element_id == eid]
            if not any(self._wizard._is_reference_valid(r, profile.profile_id) for r in refs):
                missing.append(eid)
        return missing

    def get_step_state(
        self,
        profile: CalibrationProfile | None,
        step: JourneyStep,
        has_captured_group: bool = False,
        is_incompatible: bool = False,
    ) -> JourneyStepState:
        if profile is None:
            return JourneyStepState.NOT_STARTED
        if is_incompatible:
            return JourneyStepState.INCOMPATIBLE
        all_ids = self.all_element_ids(step)
        missing = self.missing_elements_for_step(profile, step)
        if not missing:
            entry = self._data.get(profile.profile_id, {})
            rec = entry.get("recognized_elements", [])
            if isinstance(rec, list) and all(eid in rec for eid in all_ids):
                return JourneyStepState.RECOGNIZED
            return JourneyStepState.SAVED
        any_refs = [r for r in profile.references.values() if r.element_id in all_ids]
        if any_refs:
            if any(r.needs_review for r in any_refs):
                return JourneyStepState.PENDING_REVIEW
            if len(missing) < len(all_ids):
                return JourneyStepState.PENDING_REVIEW
            return JourneyStepState.NEEDS_RECAPTURE
        if self.is_skipped(profile.profile_id, step.step_id):
            return JourneyStepState.SKIPPED
        if has_captured_group:
            return JourneyStepState.CAPTURED
        return JourneyStepState.NOT_STARTED

    def assess_profile_readiness(
        self,
        profile: CalibrationProfile | None,
        desired_rarity_id: str = "rarity.legendary",
    ) -> ProfileFeatureReadiness:
        open_auto = (
            len(self._wizard.missing_for_feature(profile, "Abrir Auto", desired_rarity_id)) == 0
        )
        rarity = (
            len(
                self._wizard.missing_for_feature(
                    profile, "Configurar raridade", desired_rarity_id=desired_rarity_id
                )
            )
            == 0
        )
        hammers = len(self._wizard.missing_for_feature(profile, "Configurar martelos")) == 0
        start_ok = len(self._wizard.missing_for_feature(profile, "Iniciar forja")) == 0
        forge = open_auto and rarity and hammers and start_ok
        obs = (
            len(
                self._wizard.missing_for_feature(
                    profile, "Avaliar equipamentos", equipment_policy="OBSERVE_ONLY"
                )
            )
            == 0
        )
        equip = (
            len(
                self._wizard.missing_for_feature(
                    profile, "Avaliar equipamentos", equipment_policy="AUTO_EQUIP"
                )
            )
            == 0
        )
        sell = (
            len(
                self._wizard.missing_for_feature(
                    profile, "Avaliar equipamentos", equipment_policy="AUTO_SELL"
                )
            )
            == 0
        )
        return ProfileFeatureReadiness(
            open_auto=open_auto,
            rarity=rarity,
            hammers=hammers,
            forge=forge,
            observe_equipment=obs,
            equip=equip,
            sell=sell,
            continuous=forge and obs,
        )

    def find_step_index_for_element(self, element_id: str) -> int | None:
        for idx, step in enumerate(self._steps):
            if element_id in self.all_element_ids(step):
                return idx
        return None
