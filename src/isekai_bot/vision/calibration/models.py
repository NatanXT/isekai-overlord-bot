"""Domain models for visual calibration, independent references, ROIs, and templates."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum

CALIBRATION_PROFILE_SCHEMA_VERSION = 2
TEMPLATES_MANIFEST_SCHEMA_VERSION = 1


class ElementStatus(StrEnum):
    """Lifecycle status of a semantic element in the calibration catalog."""

    PLANNED = "PLANNED"
    OBSERVED = "OBSERVED"
    CALIBRATED = "CALIBRATED"
    VALIDATED = "VALIDATED"
    INCOMPATIBLE = "INCOMPATIBLE"
    PENDING = "PENDING"


class CompatibilityStatus(StrEnum):
    """Compatibility verdict between a calibration profile and live/target environment."""

    COMPATIBLE = "COMPATIBLE"
    REVIEW_REQUIRED = "REVIEW_REQUIRED"
    INCOMPATIBLE = "INCOMPATIBLE"
    UNKNOWN = "UNKNOWN"


class SamplePolarity(StrEnum):
    """Classification of visual template samples for future recognizers."""

    POSITIVE = "POSITIVE"
    NEGATIVE = "NEGATIVE"
    ABSENT = "ABSENT"
    UNKNOWN = "UNKNOWN"


class CalibrationState(StrEnum):
    """Explicit UI/workflow states for the visual calibration laboratory."""

    NO_PROFILE = "NO_PROFILE"
    PROFILE_LOADED = "PROFILE_LOADED"
    NO_IMAGE = "NO_IMAGE"
    IMAGE_LOADED = "IMAGE_LOADED"
    ELEMENT_SELECTED = "ELEMENT_SELECTED"
    SELECTING = "SELECTING"
    ROI_VALID = "ROI_VALID"
    ROI_INVALID = "ROI_INVALID"
    UNSAVED_CHANGES = "UNSAVED_CHANGES"
    SAVING = "SAVING"
    ERROR = "ERROR"
    INCOMPATIBLE_PROFILE = "INCOMPATIBLE_PROFILE"


POLARITY_LABELS_PT_BR: dict[SamplePolarity, str] = {
    SamplePolarity.POSITIVE: "Positiva",
    SamplePolarity.NEGATIVE: "Negativa",
    SamplePolarity.ABSENT: "Ausente",
    SamplePolarity.UNKNOWN: "Desconhecido",
}

COMPATIBILITY_LABELS_PT_BR: dict[CompatibilityStatus, str] = {
    CompatibilityStatus.COMPATIBLE: "Compatível",
    CompatibilityStatus.REVIEW_REQUIRED: "Requer revisão",
    CompatibilityStatus.INCOMPATIBLE: "Incompatível",
    CompatibilityStatus.UNKNOWN: "Desconhecido",
}


@dataclass(slots=True)
class CatalogElement:
    """Semantic UI element definition independent of localized game text."""

    element_id: str
    context: str
    display_name_pt: str
    description_pt: str
    status: ElementStatus = ElementStatus.PLANNED
    is_custom: bool = False
    supports_polarity: bool = True
    prep_instruction_pt: str = ""
    capture_instruction_pt: str = ""
    crop_instruction_pt: str = ""
    expected_state_pt: str = ""
    validation_criteria_pt: str = ""
    required_context_pt: str = "Opcional"


@dataclass(slots=True)
class RegionOfInterest:
    """Semi-open [x, x+width) x [y, y+height) region relative to game client area."""

    roi_id: str
    element_id: str
    profile_id: str
    x: int
    y: int
    width: int
    height: int
    normalized_x: float
    normalized_y: float
    normalized_width: float
    normalized_height: float
    reference_width: int
    reference_height: int
    source_capture_id: str | None
    created_at: str
    updated_at: str


@dataclass(slots=True)
class ElementReference:
    """Independent calibrated sample binding a specific source image, ROI snapshot, and PNG."""

    reference_id: str
    profile_id: str
    element_id: str
    friendly_name: str
    template_id: str
    roi_id: str
    x: int
    y: int
    width: int
    height: int
    normalized_x: float
    normalized_y: float
    normalized_width: float
    normalized_height: float
    reference_width: int
    reference_height: int
    source_image_id: str
    source_kind: str
    source_label: str
    template_rel_path: str
    template_sha256: str
    polarity: SamplePolarity = SamplePolarity.POSITIVE
    enabled: bool = True
    notes: str = ""
    dpi: int | None = None
    display_scale: int | None = None
    needs_review: bool = False
    schema_version: int = CALIBRATION_PROFILE_SCHEMA_VERSION
    created_at: str = ""
    updated_at: str = ""


@dataclass(slots=True)
class VisualTemplate:
    """Lossless PNG crop linked to a semantic element and calibration profile."""

    template_id: str
    element_id: str
    profile_id: str
    roi_id: str
    filename: str
    rel_path: str
    width: int
    height: int
    sha256: str
    created_at: str
    source_capture_id: str | None
    notes: str = ""
    status: ElementStatus = ElementStatus.CALIBRATED
    polarity: SamplePolarity = SamplePolarity.POSITIVE
    enabled: bool = True


@dataclass(slots=True)
class CalibrationProfile:
    """Persistent calibration profile with operational search ROIs and independent samples."""

    profile_id: str
    name: str
    description: str
    schema_version: int = CALIBRATION_PROFILE_SCHEMA_VERSION
    game_process_name: str = "IsekaiWaifuOverlord.exe"
    game_window_title: str = "IsekaiWaifuOverlord"
    client_width: int = 0
    client_height: int = 0
    aspect_ratio: str = "0:0"
    dpi: int | None = None
    display_scale: int | None = None
    language: str = "pt-BR"
    created_at: str = ""
    updated_at: str = ""
    calibration_status: ElementStatus = ElementStatus.PENDING
    archived: bool = False
    elements: dict[str, RegionOfInterest] = field(default_factory=dict)
    references: dict[str, ElementReference] = field(default_factory=dict)
    custom_elements: list[CatalogElement] = field(default_factory=list)
