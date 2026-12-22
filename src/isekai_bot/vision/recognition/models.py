"""Data contracts for visual recognition, state detection, and dry-run decisions."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum


class RecognitionStatus(StrEnum):
    """Outcome status of recognizing a single semantic element."""

    DETECTED = "DETECTED"
    NOT_DETECTED = "NOT_DETECTED"
    AMBIGUOUS = "AMBIGUOUS"
    NOT_CALIBRATED = "NOT_CALIBRATED"
    INCOMPATIBLE = "INCOMPATIBLE"
    INVALID_REFERENCE = "INVALID_REFERENCE"
    ERROR = "ERROR"


class ArrowClassification(StrEnum):
    """Semantic classification of the equipment comparison indicator."""

    UPGRADE = "UPGRADE"
    DOWNGRADE = "DOWNGRADE"
    AMBIGUOUS = "AMBIGUOUS"
    UNKNOWN = "UNKNOWN"
    NOT_AVAILABLE = "NOT_AVAILABLE"


class GameScreenState(StrEnum):
    """Interpreted high-level state of the game UI."""

    UNKNOWN = "UNKNOWN"
    FORGE_IDLE = "FORGE_IDLE"
    AUTO_FORGE_MENU = "AUTO_FORGE_MENU"
    EQUIPMENT_FOUND = "EQUIPMENT_FOUND"
    EQUIPMENT_COMPARISON = "EQUIPMENT_COMPARISON"
    NO_RESOURCES = "NO_RESOURCES"
    LOADING = "LOADING"
    CONFIRMATION_DIALOG = "CONFIRMATION_DIALOG"
    ERROR_DIALOG = "ERROR_DIALOG"
    INCOMPATIBLE_STATE = "INCOMPATIBLE_STATE"


class ProposedActionType(StrEnum):
    """Dry-run simulated action proposed by the decision engine (no real input)."""

    PROPOSE_OPEN_AUTO = "PROPOSE_OPEN_AUTO"
    PROPOSE_SELECT_RARITY = "PROPOSE_SELECT_RARITY"
    PROPOSE_SELECT_MAX_HAMMERS = "PROPOSE_SELECT_MAX_HAMMERS"
    PROPOSE_START_FORGE = "PROPOSE_START_FORGE"
    PROPOSE_OPEN_EQUIPMENT = "PROPOSE_OPEN_EQUIPMENT"
    PROPOSE_EQUIP = "PROPOSE_EQUIP"
    PROPOSE_SELL = "PROPOSE_SELL"
    WAIT = "WAIT"
    PAUSE = "PAUSE"


@dataclass(frozen=True, slots=True)
class BoundingBox:
    """Semi-open integer bounding box in client-area pixel coordinates."""

    x: int
    y: int
    width: int
    height: int

    @property
    def center(self) -> tuple[int, int]:
        return (self.x + self.width // 2, self.y + self.height // 2)


@dataclass(frozen=True, slots=True)
class ElementRecognitionResult:
    """Structured result for recognizing a calibrated UI element.

    Note: `score` is a normalized visual similarity metric (e.g., TM_CCOEFF_NORMED),
    not a statistical probability of correctness.
    """

    element_id: str
    friendly_name: str
    status: RecognitionStatus
    reference_id: str | None = None
    search_region: BoundingBox | None = None
    detected_box: BoundingBox | None = None
    score: float = 0.0
    threshold: float = 0.80
    second_best_score: float | None = None
    negative_score: float | None = None
    reason: str = ""
    duration_ms: float = 0.0
    session_id: str = ""
    frame_id: str = ""
    is_diagnostic_wide_search: bool = False
    calibrated_box: BoundingBox | None = None
    search_level: str = "level1_expected"


class RaritySelectorState(StrEnum):
    """Interpreted state of the rarity selector inside the Auto-forge menu."""

    UNKNOWN = "UNKNOWN"
    SELECTOR_CLOSED = "SELECTOR_CLOSED"
    SELECTOR_OPEN = "SELECTOR_OPEN"
    DESIRED_SELECTED = "DESIRED_SELECTED"
    DESIRED_AVAILABLE = "DESIRED_AVAILABLE"
    DESIRED_NOT_FOUND = "DESIRED_NOT_FOUND"
    INCONCLUSIVE = "INCONCLUSIVE"


@dataclass(frozen=True, slots=True)
class RarityRecognitionResult:
    """Detailed state of rarity selector and target rarity option."""

    state: RaritySelectorState
    desired_rarity_id: str | None
    desired_rarity_label: str
    selector_box: BoundingBox | None = None
    option_box: BoundingBox | None = None
    reason: str = ""


@dataclass(frozen=True, slots=True)
class IndicatorAnalysisResult:
    """Color + shape + template evidence for the comparison arrow indicator."""

    classification: ArrowClassification
    green_ratio: float
    red_ratio: float
    up_score: float
    down_score: float
    reason: str
    region_used: BoundingBox | None = None
    duration_ms: float = 0.0


class OptionAvailability(StrEnum):
    """Availability state of a dropdown option."""

    AVAILABLE = "AVAILABLE"
    BLOCKED = "BLOCKED"
    INCONCLUSIVE = "INCONCLUSIVE"


@dataclass(frozen=True, slots=True)
class HammerOptionCandidate:
    """Single option detected inside the hammer quantity dropdown."""

    label: str
    quantity: int | None
    box: BoundingBox
    is_available: bool
    reason: str
    availability: OptionAvailability = OptionAvailability.INCONCLUSIVE
    confidence: float = 0.0
    availability_confidence: float = 0.0
    quantity_confidence: float = 0.0


@dataclass(frozen=True, slots=True)
class HammerRecognitionResult:
    """Interpretation of hammer selector, dropdown options, and blocked states."""

    region_used: BoundingBox | None
    max_button_detected: bool
    quantity_region_present: bool
    estimated_count: int | None
    reason: str
    selector_box: BoundingBox | None = None
    options_region_box: BoundingBox | None = None
    is_dropdown_open: bool = False
    options: tuple[HammerOptionCandidate, ...] = ()
    best_available_option: HammerOptionCandidate | None = None
    has_blocked_options: bool = False


@dataclass(frozen=True, slots=True)
class GameStateSnapshot:
    """Aggregated visual state of a single analyzed frame."""

    state: GameScreenState
    reason: str
    session_id: str
    frame_id: str
    frame_width: int
    frame_height: int
    element_results: dict[str, ElementRecognitionResult] = field(default_factory=dict)
    indicator_result: IndicatorAnalysisResult | None = None
    hammer_result: HammerRecognitionResult | None = None
    rarity_result: RarityRecognitionResult | None = None
    is_compatible: bool = True
    compatibility_status: str = "UNKNOWN"
    is_offline: bool = False
    duration_ms: float = 0.0


@dataclass(frozen=True, slots=True)
class ProposedActionDecision:
    """Dry-run operational proposal; never executes real input in R0.1.0-C."""

    action: ProposedActionType
    reason: str
    target_element_id: str | None = None
    target_box: BoundingBox | None = None
    requires_pause: bool = False
    dry_run_only: bool = True
    is_offline: bool = False
    execution_blocked_reason: str = "Modo simulação (R0.1.0-C): automação de entrada desabilitada."


@dataclass(frozen=True, slots=True)
class ProfileReadinessReport:
    """Diagnostic summary of calibrated vs missing elements in a profile."""

    profile_id: str
    profile_name: str
    ready_elements: list[str]
    missing_elements: list[str]
    needs_review_elements: list[str]
    disabled_only_elements: list[str]
    is_mvp_ready: bool
    summary_pt: str
