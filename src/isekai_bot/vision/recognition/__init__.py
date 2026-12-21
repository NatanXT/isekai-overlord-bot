"""Visual recognition engine for Isekai Overlord Bot (R0.1.0-C)."""

from isekai_bot.vision.recognition.color_analyzer import ColorAnalyzer
from isekai_bot.vision.recognition.decision_engine import DecisionEngine
from isekai_bot.vision.recognition.game_state_detector import GameStateDetector
from isekai_bot.vision.recognition.models import (
    ArrowClassification,
    BoundingBox,
    ElementRecognitionResult,
    GameScreenState,
    GameStateSnapshot,
    HammerRecognitionResult,
    IndicatorAnalysisResult,
    ProfileReadinessReport,
    ProposedActionDecision,
    ProposedActionType,
    RarityRecognitionResult,
    RaritySelectorState,
    RecognitionStatus,
)
from isekai_bot.vision.recognition.recognition_service import RecognitionService
from isekai_bot.vision.recognition.template_cache import TemplateCache
from isekai_bot.vision.recognition.template_matcher import TemplateMatcher

__all__ = [
    "ArrowClassification",
    "BoundingBox",
    "ColorAnalyzer",
    "DecisionEngine",
    "ElementRecognitionResult",
    "GameScreenState",
    "GameStateDetector",
    "GameStateSnapshot",
    "HammerRecognitionResult",
    "IndicatorAnalysisResult",
    "ProfileReadinessReport",
    "ProposedActionDecision",
    "ProposedActionType",
    "RarityRecognitionResult",
    "RaritySelectorState",
    "RecognitionService",
    "RecognitionStatus",
    "TemplateCache",
    "TemplateMatcher",
]
