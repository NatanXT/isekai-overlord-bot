"""Unit tests for persistent JSON configuration, schema v2, and v1->v2 migration."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from isekai_bot.core.config import SCHEMA_VERSION, AppConfig, ConfigManager
from isekai_bot.core.exceptions import ConfigurationError


def test_load_returns_defaults_when_file_missing(tmp_path: Path) -> None:
    cfg_path = tmp_path / "settings.json"
    manager = ConfigManager(cfg_path)

    cfg = manager.load()

    assert cfg.schema_version == SCHEMA_VERSION
    assert "IsekaiWaifuOverlord.exe" in cfg.window_detection.expected_process_names
    assert "Isekai: Waifu Overlord" in cfg.window_detection.expected_titles
    assert cfg.storage.max_saved_captures == 100
    assert cfg.storage.max_storage_mb == 500
    assert cfg.storage.min_free_disk_mb == 1024
    assert cfg.storage.retention_enabled is True
    assert cfg.storage.auto_save_enabled is False


def test_load_handles_invalid_json_safely(tmp_path: Path) -> None:
    cfg_path = tmp_path / "settings.json"
    cfg_path.write_text("{invalid json!!!", encoding="utf-8")
    manager = ConfigManager(cfg_path)

    cfg = manager.load()

    assert cfg.schema_version == SCHEMA_VERSION
    assert cfg.storage.max_saved_captures == 100


def test_load_handles_incompatible_schema_version(tmp_path: Path) -> None:
    cfg_path = tmp_path / "settings.json"
    cfg_path.write_text(json.dumps({"schema_version": 999}), encoding="utf-8")
    manager = ConfigManager(cfg_path)

    cfg = manager.load()

    assert cfg.schema_version == SCHEMA_VERSION
    assert "IsekaiWaifuOverlord.exe" in cfg.window_detection.expected_process_names


def test_load_migrates_v1_to_v2_preserving_preferences(tmp_path: Path) -> None:
    cfg_path = tmp_path / "settings.json"
    v1_payload = {
        "schema_version": 1,
        "target_titles": ["Isekai: Waifu Overlord", "Custom Title"],
        "excluded_processes": ["steam.exe"],
        "ui": {"window_width": 1300, "window_height": 840, "max_log_lines": 250},
    }
    cfg_path.write_text(json.dumps(v1_payload), encoding="utf-8")
    manager = ConfigManager(cfg_path)

    cfg = manager.load()

    assert cfg.schema_version == SCHEMA_VERSION
    assert "IsekaiWaifuOverlord.exe" in cfg.window_detection.expected_process_names
    assert "Custom Title" in cfg.window_detection.expected_titles
    assert cfg.ui.window_width == 1300
    assert cfg.ui.max_log_lines == 250


def test_load_coerces_invalid_storage_limits_to_safe_defaults(tmp_path: Path) -> None:
    cfg_path = tmp_path / "settings.json"
    payload = {
        "schema_version": SCHEMA_VERSION,
        "storage": {
            "data_root": "  D:\\IsekaiData  ",
            "max_saved_captures": -5,
            "max_storage_mb": 0,
            "min_free_disk_mb": 10,
            "retention_enabled": "yes",
        },
        "unknown_field": True,
    }
    cfg_path.write_text(json.dumps(payload), encoding="utf-8")
    manager = ConfigManager(cfg_path)

    cfg = manager.load()

    assert cfg.storage.data_root == "D:\\IsekaiData"
    assert cfg.storage.max_saved_captures == 100
    assert cfg.storage.max_storage_mb == 500
    assert cfg.storage.min_free_disk_mb == 1024
    assert cfg.storage.retention_enabled is True


def test_save_and_load_roundtrip(tmp_path: Path) -> None:
    cfg_path = tmp_path / "nested" / "settings.json"
    manager = ConfigManager(cfg_path)
    cfg = AppConfig.default(data_root=tmp_path / "data")
    cfg.storage.max_saved_captures = 25
    cfg.ui.window_width = 1366

    manager.save(cfg)
    reloaded = manager.load()

    assert reloaded.ui.window_width == 1366
    assert reloaded.storage.max_saved_captures == 25
    assert reloaded.storage.data_root == str(tmp_path / "data")


def test_save_failure_preserves_existing_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg_path = tmp_path / "settings.json"
    manager = ConfigManager(cfg_path)
    original = AppConfig.default()
    original.storage.max_saved_captures = 42
    manager.save(original)

    def _fail_replace(*_args: object, **_kwargs: object) -> None:
        raise OSError("Simulated disk error")

    monkeypatch.setattr("isekai_bot.core.config.os.replace", _fail_replace)
    monkeypatch.setattr("isekai_bot.core.config.time.sleep", lambda _s: None)

    updated = AppConfig.default()
    updated.storage.max_saved_captures = 999
    with pytest.raises(ConfigurationError):
        manager.save(updated)

    assert manager.load().storage.max_saved_captures == 42


def test_load_handles_read_oserror(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cfg_path = tmp_path / "settings.json"
    cfg_path.write_text("{}", encoding="utf-8")
    manager = ConfigManager(cfg_path)

    def _fail_read(*_args: object, **_kwargs: object) -> str:
        raise OSError("Permission denied")

    monkeypatch.setattr(Path, "read_text", _fail_read)
    cfg = manager.load()
    assert cfg.schema_version == SCHEMA_VERSION
