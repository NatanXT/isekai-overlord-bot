"""Input adapter separating SimulatedInputBackend from WindowsInputBackend."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


class InputBackendProtocol(Protocol):
    """Protocol implemented by both simulated and Win32 mouse backends."""

    is_simulation: bool

    def click_at(self, screen_x: int, screen_y: int) -> None: ...


@dataclass(frozen=True, slots=True)
class SimulatedClickRecord:
    """Recorded simulated click for deterministic test verification."""

    screen_x: int
    screen_y: int


class SimulatedInputBackend:
    """Never moves or clicks the real mouse; records every dispatched coordinate."""

    is_simulation: bool = True

    def __init__(self) -> None:
        self.clicks: list[SimulatedClickRecord] = []

    def click_at(self, screen_x: int, screen_y: int) -> None:
        self.clicks.append(SimulatedClickRecord(screen_x=int(screen_x), screen_y=int(screen_y)))


class InputAdapter:
    """Routes click commands to either SimulatedInputBackend or WindowsInputBackend."""

    def __init__(
        self,
        simulated_backend: SimulatedInputBackend | None = None,
        real_backend: InputBackendProtocol | None = None,
    ) -> None:
        self._simulated = simulated_backend or SimulatedInputBackend()
        self._real = real_backend

    @property
    def simulated_backend(self) -> SimulatedInputBackend:
        return self._simulated

    def dispatch_click(self, screen_x: int, screen_y: int, use_real: bool) -> bool:
        """Execute a click using the selected backend; returns True if simulated."""
        if not use_real or self._real is None:
            self._simulated.click_at(screen_x, screen_y)
            return True
        self._real.click_at(screen_x, screen_y)
        return False
