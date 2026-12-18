"""Typed models for Windows windows, geometry, identity, and monitors."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True, slots=True)
class MonitorInfo:
    """Display monitor metadata and DPI scaling."""

    name: str
    left: int
    top: int
    right: int
    bottom: int
    width: int
    height: int
    is_primary: bool
    dpi_x: int | None = None
    dpi_y: int | None = None
    scale_percent: int | None = None


@dataclass(frozen=True, slots=True)
class WindowGeometry:
    """Client and outer window coordinates in physical screen pixels."""

    client_left: int
    client_top: int
    client_width: int
    client_height: int
    window_left: int
    window_top: int
    window_width: int
    window_height: int

    def is_valid_client_area(self) -> bool:
        """Return True when the client area has positive dimensions."""
        return self.client_width > 0 and self.client_height > 0

    def as_mss_region(self) -> dict[str, int]:
        """Return MSS monitor dict for the client area."""
        return {
            "left": self.client_left,
            "top": self.client_top,
            "width": self.client_width,
            "height": self.client_height,
        }

    def client_to_screen(self, x: int, y: int) -> tuple[int, int]:
        """Convert client-relative coordinates to physical screen coordinates."""
        return (self.client_left + x, self.client_top + y)

    def screen_to_client(self, x: int, y: int) -> tuple[int, int]:
        """Convert physical screen coordinates to client-relative coordinates."""
        return (x - self.client_left, y - self.client_top)


@dataclass(frozen=True, slots=True)
class WindowIdentity:
    """Composite identity used to detect HWND reuse or process changes."""

    hwnd: int
    pid: int
    process_name: str | None = None
    title: str | None = None
    executable_path: str | None = None
    class_name: str | None = None
    process_created_at: int | None = None
    session_id: str | None = None


@dataclass(frozen=True, slots=True)
class WindowState:
    """Live visibility and focus flags of a window."""

    is_visible: bool
    is_minimized: bool
    is_foreground: bool
    is_valid: bool = True


@dataclass(frozen=True, slots=True)
class WindowInfo:
    """Complete diagnostic snapshot of a top-level window."""

    identity: WindowIdentity
    title: str
    geometry: WindowGeometry
    state: WindowState
    monitor: MonitorInfo | None
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class WindowCandidate:
    """Window matched against canonical game executable and title criteria."""

    window: WindowInfo
    match_score: float
    match_reason: str
    is_validated_game: bool = True
