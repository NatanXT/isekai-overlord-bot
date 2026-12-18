"""Semantic design tokens for the Isekai Overlord Bot UI."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class ThemeTokens:
    """Centralized colors, typography, spacing, radii, and dimensions."""

    name: str = "dark"

    # Surfaces
    bg_primary: str = "#0E1117"
    bg_secondary: str = "#161B22"
    surface: str = "#1E242E"
    surface_elevated: str = "#252C38"
    border: str = "#30363D"

    # Text
    text_primary: str = "#F0F6FC"
    text_secondary: str = "#8B949E"

    # Semantic accents
    accent: str = "#2F81F7"
    accent_hover: str = "#58A6FF"
    success: str = "#3FB950"
    success_hover: str = "#56D364"
    error: str = "#F85149"
    error_hover: str = "#FF7B72"
    warning: str = "#D29922"
    info: str = "#58A6FF"

    # Disabled
    disabled_bg: str = "#21262D"
    disabled_text: str = "#6E7681"

    # Spacing
    pad_xs: int = 4
    pad_sm: int = 8
    pad_md: int = 12
    pad_lg: int = 16

    # Radii
    radius_sm: int = 6
    radius_md: int = 10
    radius_lg: int = 12

    # Typography
    font_family: str = "Segoe UI"
    font_mono: str = "Consolas"
    font_size_title: int = 18
    font_size_section: int = 14
    font_size_body: int = 12
    font_size_small: int = 11

    # Dimensions
    button_height: int = 32
    min_window_width: int = 1040
    min_window_height: int = 700


DARK_TOKENS = ThemeTokens()
