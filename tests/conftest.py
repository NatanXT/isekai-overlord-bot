"""Shared pytest fixtures."""

from __future__ import annotations

from collections.abc import Iterator

import customtkinter as ctk
import pytest


@pytest.fixture(scope="session")
def ctk_root() -> Iterator[ctk.CTk]:
    """Single session-scoped CTk root to avoid Windows CTk destroy/recreate handle errors."""
    root = ctk.CTk()
    root.withdraw()
    yield root
    root.destroy()
