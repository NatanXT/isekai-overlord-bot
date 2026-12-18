"""Windows platform integration."""

from isekai_bot.platform.windows.dpi import (
    DpiAwarenessResult,
    configure_dpi_awareness,
    dpi_to_scale_percent,
    get_dpi_for_monitor,
    get_dpi_for_window,
)
from isekai_bot.platform.windows.window_manager import (
    DEFAULT_EXPECTED_PROCESS_NAMES,
    DEFAULT_EXPECTED_TITLES,
    KNOWN_NON_GAME_PROCESSES,
    Win32WindowBackend,
    WindowManager,
    find_game_candidates,
    is_excluded_window,
    is_expected_process,
    normalize_title,
    score_window_candidate,
)
from isekai_bot.platform.windows.window_models import (
    MonitorInfo,
    WindowCandidate,
    WindowGeometry,
    WindowIdentity,
    WindowInfo,
    WindowState,
)

__all__ = [
    "DEFAULT_EXPECTED_PROCESS_NAMES",
    "DEFAULT_EXPECTED_TITLES",
    "DpiAwarenessResult",
    "KNOWN_NON_GAME_PROCESSES",
    "MonitorInfo",
    "Win32WindowBackend",
    "WindowCandidate",
    "WindowGeometry",
    "WindowIdentity",
    "WindowInfo",
    "WindowManager",
    "WindowState",
    "configure_dpi_awareness",
    "dpi_to_scale_percent",
    "find_game_candidates",
    "get_dpi_for_monitor",
    "get_dpi_for_window",
    "is_excluded_window",
    "is_expected_process",
    "normalize_title",
    "score_window_candidate",
]
