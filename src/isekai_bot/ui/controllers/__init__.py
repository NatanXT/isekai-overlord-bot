"""UI controllers package."""

from isekai_bot.ui.controllers.automation_controller import (
    AutomationController,
    AutomationUiCallbacks,
)
from isekai_bot.ui.controllers.calibration_controller import (
    CalibrationController,
    CalibrationUiCallbacks,
)
from isekai_bot.ui.controllers.diagnostics_controller import DiagnosticsController, UiCallbacks
from isekai_bot.ui.controllers.recognition_controller import (
    RecognitionController,
    RecognitionUiCallbacks,
)

__all__ = [
    "AutomationController",
    "AutomationUiCallbacks",
    "CalibrationController",
    "CalibrationUiCallbacks",
    "DiagnosticsController",
    "RecognitionController",
    "RecognitionUiCallbacks",
    "UiCallbacks",
]
