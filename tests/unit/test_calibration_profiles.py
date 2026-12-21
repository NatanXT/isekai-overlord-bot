"""Unit tests for calibration profiles, persistence, and compatibility checks."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest

from isekai_bot.core.exceptions import StorageError
from isekai_bot.core.paths import ensure_directories, resolve_app_paths
from isekai_bot.platform.windows.window_models import (
    MonitorInfo,
    WindowGeometry,
    WindowIdentity,
    WindowInfo,
    WindowState,
)
from isekai_bot.vision.calibration.calibration_service import CalibrationService
from isekai_bot.vision.calibration.models import CompatibilityStatus


def _make_win(
    proc: str = "IsekaiWaifuOverlord.exe", w: int = 1280, h: int = 720, dpi: int = 96
) -> WindowInfo:
    return WindowInfo(
        identity=WindowIdentity(hwnd=1, pid=2, process_name=proc, title="IsekaiWaifuOverlord"),
        title="IsekaiWaifuOverlord",
        geometry=WindowGeometry(0, 0, w, h, 0, 0, w, h),
        state=WindowState(is_visible=True, is_minimized=False, is_foreground=True),
        monitor=MonitorInfo("DISPLAY1", 0, 0, 1920, 1080, 1920, 1080, True, dpi, dpi, 100),
        updated_at=datetime.now(),
    )


def test_profile_create_reopen_duplicate_and_roi_roundtrip(tmp_path: Path) -> None:
    paths = resolve_app_paths(bootstrap_dir=tmp_path / "boot", data_root=tmp_path / "data")
    ensure_directories(paths)
    svc = CalibrationService(paths)

    prof = svc.create_profile("Principal 720p", "Teste", window=_make_win())
    svc.save_roi(prof, "forge.auto_button", 10, 20, 100, 40, 1280, 720)

    reloaded = svc.profiles_repo.load(prof.profile_id)
    assert reloaded.name == "Principal 720p"
    assert "forge.auto_button" in reloaded.elements
    assert reloaded.elements["forge.auto_button"].width == 100

    dup = svc.duplicate_profile(prof.profile_id, "Cópia 720p")
    assert dup.profile_id != prof.profile_id
    assert "forge.auto_button" in dup.elements


def test_profile_compatibility_classification(tmp_path: Path) -> None:
    paths = resolve_app_paths(bootstrap_dir=tmp_path / "boot", data_root=tmp_path / "data")
    ensure_directories(paths)
    svc = CalibrationService(paths)

    prof = svc.create_profile("720p", window=_make_win(w=1280, h=720, dpi=96))
    assert (
        svc.check_compatibility(prof, _make_win(w=1280, h=720, dpi=96)).status
        == CompatibilityStatus.COMPATIBLE
    )
    assert (
        svc.check_compatibility(prof, _make_win(w=1920, h=1080, dpi=96)).status
        == CompatibilityStatus.REVIEW_REQUIRED
    )
    assert (
        svc.check_compatibility(prof, _make_win(w=1280, h=720, dpi=144)).status
        == CompatibilityStatus.REVIEW_REQUIRED
    )
    assert (
        svc.check_compatibility(prof, _make_win(proc="chrome.exe")).status
        == CompatibilityStatus.INCOMPATIBLE
    )
    assert svc.check_compatibility(prof, None).status == CompatibilityStatus.UNKNOWN


def test_invalid_profile_schema_raises(tmp_path: Path) -> None:
    paths = resolve_app_paths(bootstrap_dir=tmp_path / "boot", data_root=tmp_path / "data")
    ensure_directories(paths)
    svc = CalibrationService(paths)

    bad_file = paths.calibration_profiles_dir / "bad.json"
    bad_file.write_text('{"schema_version": 999}', encoding="utf-8")
    with pytest.raises(StorageError):
        svc.profiles_repo.load("bad")
