"""Core infrastructure package."""

from isekai_bot.core.config import (
    AppConfig,
    ConfigManager,
    StorageSettings,
    WindowDetectionSettings,
)
from isekai_bot.core.exceptions import IsekaiBotError
from isekai_bot.core.paths import (
    AppPaths,
    PathValidationResult,
    ensure_directories,
    resolve_app_paths,
    validate_data_root_path,
)
from isekai_bot.core.resources import get_process_working_set_mb
from isekai_bot.core.state import AppState, StateManager, StateSnapshot

__all__ = [
    "AppConfig",
    "AppPaths",
    "AppState",
    "ConfigManager",
    "IsekaiBotError",
    "PathValidationResult",
    "StateManager",
    "StateSnapshot",
    "StorageSettings",
    "WindowDetectionSettings",
    "ensure_directories",
    "get_process_working_set_mb",
    "resolve_app_paths",
    "validate_data_root_path",
]
