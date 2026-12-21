"""Visual calibration infrastructure package."""

from isekai_bot.vision.calibration.calibration_service import (
    CalibrationService,
    compute_image_source_id,
)
from isekai_bot.vision.calibration.catalog import BUILTIN_ELEMENTS, ElementCatalog
from isekai_bot.vision.calibration.geometry import (
    ViewportTransform,
    compute_normalized_roi,
    crop_bgr_region,
    project_normalized_roi,
    validate_roi_bounds,
)
from isekai_bot.vision.calibration.models import (
    COMPATIBILITY_LABELS_PT_BR,
    POLARITY_LABELS_PT_BR,
    CalibrationProfile,
    CalibrationState,
    CatalogElement,
    CompatibilityStatus,
    ElementReference,
    ElementStatus,
    RegionOfInterest,
    SamplePolarity,
    VisualTemplate,
)
from isekai_bot.vision.calibration.profile_repository import ProfileRepository
from isekai_bot.vision.calibration.template_repository import TemplateRepository
from isekai_bot.vision.calibration.validation import (
    CompatibilityReport,
    compute_aspect_ratio,
    validate_profile_compatibility,
)

__all__ = [
    "BUILTIN_ELEMENTS",
    "COMPATIBILITY_LABELS_PT_BR",
    "CalibrationProfile",
    "CalibrationService",
    "CalibrationState",
    "CatalogElement",
    "CompatibilityReport",
    "CompatibilityStatus",
    "ElementCatalog",
    "ElementReference",
    "ElementStatus",
    "POLARITY_LABELS_PT_BR",
    "ProfileRepository",
    "RegionOfInterest",
    "SamplePolarity",
    "TemplateRepository",
    "ViewportTransform",
    "VisualTemplate",
    "compute_aspect_ratio",
    "compute_image_source_id",
    "compute_normalized_roi",
    "crop_bgr_region",
    "project_normalized_roi",
    "validate_profile_compatibility",
    "validate_roi_bounds",
]
