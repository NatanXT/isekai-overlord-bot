"""Guided step-by-step calibration wizard (R0.1.0-I / R0.1.0-Z.1)."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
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
