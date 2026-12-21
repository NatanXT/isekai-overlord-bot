"""Forge operational automation package for R0.1.0-D."""

from isekai_bot.automation.action_executor import ActionExecutor
from isekai_bot.automation.click_validation import ClickValidationContext, ClickValidator
from isekai_bot.automation.forge_workflow import ForgeWorkflowEngine, assess_forge_readiness
from isekai_bot.automation.input_adapter import (
    InputAdapter,
    SimulatedClickRecord,
    SimulatedInputBackend,
)
from isekai_bot.automation.models import (
    ActionExecutionStatus,
    AutomationActionRequest,
    AutomationActionResult,
    AutomationActionType,
    ExecutionMode,
    ForgeReadinessItem,
    ForgeReadinessReport,
    ForgeWorkflowProgress,
    StepStatus,
    WorkflowState,
)

__all__ = [
    "ActionExecutionStatus",
    "ActionExecutor",
    "AutomationActionRequest",
    "AutomationActionResult",
    "AutomationActionType",
    "ClickValidationContext",
    "ClickValidator",
    "ExecutionMode",
    "ForgeReadinessItem",
    "ForgeReadinessReport",
    "ForgeWorkflowEngine",
    "ForgeWorkflowProgress",
    "InputAdapter",
    "SimulatedClickRecord",
    "SimulatedInputBackend",
    "StepStatus",
    "WorkflowState",
    "assess_forge_readiness",
]
