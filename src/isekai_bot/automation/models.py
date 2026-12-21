"""Data contracts for R0.1.0-D forge automation, readiness, and action execution."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum


class ExecutionMode(StrEnum):
    """Supported execution modes."""

    SIMULATION = "SIMULATION"
    TEST_OPEN_AUTO = "TEST_OPEN_AUTO"
    SINGLE_FORGE_RUN = "SINGLE_FORGE_RUN"
    CONTINUOUS_CYCLE = "CONTINUOUS_CYCLE"


class EquipmentPolicy(StrEnum):
    """Policy for handling found/compared equipment (R0.1.0-E)."""

    OBSERVE_ONLY = "OBSERVE_ONLY"
    RECOMMEND_ONLY = "RECOMMEND_ONLY"
    AUTO_EQUIP = "AUTO_EQUIP"
    AUTO_SELL = "AUTO_SELL"
    FULL_MANAGEMENT = "FULL_MANAGEMENT"


class HammerStrategy(StrEnum):
    """Strategy for selecting hammer quantity in the Auto-forge menu."""

    MAX_AVAILABLE = "MAX_AVAILABLE"
    CUSTOM_QUANTITY = "CUSTOM_QUANTITY"


class AutomationActionType(StrEnum):
    """Operational actions permitted across forge and equipment management."""

    OPEN_AUTO = "OPEN_AUTO"
    OPEN_RARITY_SELECTOR = "OPEN_RARITY_SELECTOR"
    SELECT_RARITY = "SELECT_RARITY"
    OPEN_HAMMER_SELECTOR = "OPEN_HAMMER_SELECTOR"
    SELECT_HAMMER_OPTION = "SELECT_HAMMER_OPTION"
    SELECT_MAX_HAMMERS = "SELECT_MAX_HAMMERS"
    START_FORGE = "START_FORGE"
    OPEN_EQUIPMENT = "OPEN_EQUIPMENT"
    EQUIP_ITEM = "EQUIP_ITEM"
    SELL_ITEM = "SELL_ITEM"
    WAIT = "WAIT"
    PAUSE = "PAUSE"


class WorkflowState(StrEnum):
    """Explicit state machine states for the forge automation workflow."""

    IDLE = "IDLE"
    PREFLIGHT_CHECK = "PREFLIGHT_CHECK"
    READY = "READY"
    WAITING_FOR_GAME_FOCUS = "WAITING_FOR_GAME_FOCUS"
    OPENING_AUTO = "OPENING_AUTO"
    VERIFYING_AUTO_MENU = "VERIFYING_AUTO_MENU"
    CHECKING_RARITY = "CHECKING_RARITY"
    OPENING_RARITY_SELECTOR = "OPENING_RARITY_SELECTOR"
    SELECTING_RARITY = "SELECTING_RARITY"
    VERIFYING_RARITY = "VERIFYING_RARITY"
    CHECKING_HAMMERS = "CHECKING_HAMMERS"
    SELECTING_MAX_HAMMERS = "SELECTING_MAX_HAMMERS"
    VERIFYING_MAX_HAMMERS = "VERIFYING_MAX_HAMMERS"
    WAITING_USER_CONFIRMATION = "WAITING_USER_CONFIRMATION"
    READY_TO_START_FORGE = "READY_TO_START_FORGE"
    STARTING_FORGE = "STARTING_FORGE"
    VERIFYING_FORGE_STARTED = "VERIFYING_FORGE_STARTED"
    FORGE_STARTED = "FORGE_STARTED"
    OPENING_EQUIPMENT = "OPENING_EQUIPMENT"
    EVALUATING_EQUIPMENT = "EVALUATING_EQUIPMENT"
    EQUIPPING_ITEM = "EQUIPPING_ITEM"
    SELLING_ITEM = "SELLING_ITEM"
    VERIFYING_EQUIPMENT_ACTION = "VERIFYING_EQUIPMENT_ACTION"
    COMPLETED = "COMPLETED"
    PAUSED = "PAUSED"
    STOPPED = "STOPPED"
    TIMEOUT = "TIMEOUT"
    ERROR = "ERROR"


class StepStatus(StrEnum):
    """Status of an individual workflow step in the UI progress tracker."""

    PENDING = "PENDING"
    RUNNING = "RUNNING"
    CONFIRMED = "CONFIRMED"
    INCONCLUSIVE = "INCONCLUSIVE"
    FAILED = "FAILED"
    INTERRUPTED = "INTERRUPTED"


class ActionExecutionStatus(StrEnum):
    """Outcome of a single ActionExecutor dispatch."""

    PENDING = "PENDING"
    SIMULATED = "SIMULATED"
    SENT = "SENT"
    REJECTED = "REJECTED"
    FAILED = "FAILED"


@dataclass(frozen=True, slots=True)
class AutomationActionRequest:
    """Structured operational action contract with full session/frame provenance."""

    action_id: str
    action_type: AutomationActionType
    target_element_id: str
    client_x: int
    client_y: int
    session_id: str
    frame_id: str
    frame_captured_monotonic: float
    profile_id: str
    profile_revision: str
    expected_state: str
    preconditions: tuple[str, ...]
    expected_postcondition: str
    justification: str
    max_attempts: int = 1
    timeout_s: float = 5.0
    frame_client_left: int | None = None
    frame_client_top: int | None = None
    frame_monitor_name: str | None = None
    frame_dpi: int | None = None


@dataclass(frozen=True, slots=True)
class AutomationActionResult:
    """Execution outcome of an AutomationActionRequest."""

    action_id: str
    action_type: AutomationActionType
    status: ActionExecutionStatus
    screen_x: int | None = None
    screen_y: int | None = None
    is_simulated: bool = True
    reason: str = ""


@dataclass(frozen=True, slots=True)
class ForgeReadinessItem:
    """Readiness status of a single element required by a forge mode."""

    element_id: str
    label_pt: str
    ready: bool
    status_pt: str


@dataclass(frozen=True, slots=True)
class ForgeReadinessReport:
    """Mode-specific readiness report (Open Auto vs Full Single Forge)."""

    profile_id: str
    profile_name: str
    test_open_auto_ready: bool
    test_open_auto_reason: str
    single_forge_ready: bool
    single_forge_reason: str
    items: tuple[ForgeReadinessItem, ...]
    mode_readiness: dict[str, tuple[bool, str]] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class ForgeWorkflowProgress:
    """Snapshot of the workflow state and per-step progress for UI rendering."""

    run_id: str
    mode: ExecutionMode
    state: WorkflowState
    steps: dict[str, StepStatus] = field(default_factory=dict)
    last_action: str = "-"
    next_action: str = "-"
    recognized_rarity: str = "-"
    selected_hammers: str = "Não confirmado"
    elapsed_s: float = 0.0
    reason: str = ""
    manual_confirmation_needed: bool = False
    manual_confirmation_prompt: str = ""
    cycles_completed: int = 0
    forges_started: int = 0
    forges_confirmed: int = 0
    hammers_reserved: int = 0
    hammers_consumed: int = 0
    equipments_found: int = 0
    equipments_equipped: int = 0
    equipments_sold: int = 0
    equipments_waiting: int = 0
    recommended_action: str = "-"
