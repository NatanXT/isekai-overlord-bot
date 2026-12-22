"""Persistent JSON configuration management with schema migration and atomic writes."""

from __future__ import annotations

import json
import logging
import os
import tempfile
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from isekai_bot.core.exceptions import ConfigurationError

logger = logging.getLogger(__name__)

SCHEMA_VERSION = 2
DEFAULT_EXPECTED_PROCESS_NAMES: tuple[str, ...] = ("IsekaiWaifuOverlord.exe",)
DEFAULT_EXPECTED_TITLES: tuple[str, ...] = (
    "IsekaiWaifuOverlord",
    "Isekai: Waifu Overlord",
    "Isekai Waifu Overlord",
)
DEFAULT_EXCLUDED_PROCESSES: tuple[str, ...] = (
    "steam.exe",
    "steamwebhelper.exe",
    "gameoverlayui.exe",
)


@dataclass(slots=True)
class StorageSettings:
    """Storage, retention, and disk safety preferences."""

    data_root: str | None = None
    retention_enabled: bool = True
    max_saved_captures: int = 100
    max_storage_mb: int = 500
    retention_policy: str = "oldest_first"
    cleanup_on_startup: bool = True
    cleanup_after_save: bool = True
    auto_save_enabled: bool = False
    min_free_disk_mb: int = 1024


@dataclass(slots=True)
class WindowDetectionSettings:
    """Canonical game window identification preferences."""

    expected_process_names: list[str] = field(
        default_factory=lambda: list(DEFAULT_EXPECTED_PROCESS_NAMES)
    )
    expected_titles: list[str] = field(default_factory=lambda: list(DEFAULT_EXPECTED_TITLES))
    excluded_processes: list[str] = field(default_factory=lambda: list(DEFAULT_EXCLUDED_PROCESSES))


@dataclass(slots=True)
class RecognitionSettings:
    """Visual recognition and dry-run monitoring settings."""

    default_threshold: float = 0.80
    search_margin_px: int = 32
    monitor_interval_ms: int = 1000
    diagnostic_wide_search: bool = False


@dataclass(slots=True)
class UiSettings:
    """Interface-related user preferences."""

    theme: str = "dark"
    window_width: int = 1220
    window_height: int = 820
    max_log_lines: int = 400
    last_profile_id: str | None = None


@dataclass(slots=True)
class AppConfig:
    """Root application configuration persisted in bootstrap settings.json."""

    schema_version: int = SCHEMA_VERSION
    storage: StorageSettings = field(default_factory=StorageSettings)
    window_detection: WindowDetectionSettings = field(default_factory=WindowDetectionSettings)
    recognition: RecognitionSettings = field(default_factory=RecognitionSettings)
    ui: UiSettings = field(default_factory=UiSettings)

    @classmethod
    def default(cls, data_root: Path | None = None) -> AppConfig:
        """Build a default configuration."""
        return cls(
            storage=StorageSettings(
                data_root=str(data_root) if data_root is not None else None,
            )
        )


def _coerce_str_list(value: Any, fallback: list[str]) -> list[str]:
    if not isinstance(value, list):
        return list(fallback)
    items = [str(item).strip() for item in value if isinstance(item, str) and item.strip()]
    return items if items else list(fallback)


def _coerce_int(value: Any, fallback: int, minimum: int = 1) -> int:
    if isinstance(value, int) and not isinstance(value, bool) and value >= minimum:
        return value
    return fallback


def _coerce_bool(value: Any, fallback: bool) -> bool:
    if isinstance(value, bool):
        return value
    return fallback


class ConfigManager:
    """Loads, migrates, and atomically persists local JSON configuration."""

    def __init__(self, config_file: Path) -> None:
        self.config_file = config_file

    def load(self) -> AppConfig:
        """Load configuration from disk, migrating v1 -> v2 or falling back safely."""
        default_cfg = AppConfig.default()
        if not self.config_file.exists():
            logger.info("Arquivo de configuração ausente em %s; usando padrões.", self.config_file)
            return default_cfg

        try:
            raw_text = self.config_file.read_text(encoding="utf-8")
        except OSError as exc:
            logger.error("Falha ao ler configuração em %s: %s", self.config_file, exc)
            return default_cfg

        try:
            data = json.loads(raw_text)
        except json.JSONDecodeError as exc:
            logger.error("JSON inválido em %s: %s; usando padrões.", self.config_file, exc)
            return default_cfg

        if not isinstance(data, dict):
            logger.warning(
                "Formato inválido de configuração em %s; usando padrões.", self.config_file
            )
            return default_cfg

        schema_version = data.get("schema_version")
        if schema_version == 1:
            return self._migrate_v1(data, default_cfg)
        if schema_version != SCHEMA_VERSION:
            logger.warning(
                "Versão de schema incompatível (%r != %s) em %s; usando padrões.",
                schema_version,
                SCHEMA_VERSION,
                self.config_file,
            )
            return default_cfg

        storage_raw = data.get("storage") if isinstance(data.get("storage"), dict) else {}
        win_raw = (
            data.get("window_detection") if isinstance(data.get("window_detection"), dict) else {}
        )
        rec_raw = data.get("recognition") if isinstance(data.get("recognition"), dict) else {}
        ui_raw = data.get("ui") if isinstance(data.get("ui"), dict) else {}

        data_root_val = storage_raw.get("data_root")
        data_root = (
            data_root_val.strip()
            if isinstance(data_root_val, str) and data_root_val.strip()
            else None
        )

        policy = storage_raw.get("retention_policy")
        if policy not in {"oldest_first"}:
            policy = "oldest_first"

        return AppConfig(
            schema_version=SCHEMA_VERSION,
            storage=StorageSettings(
                data_root=data_root,
                retention_enabled=_coerce_bool(
                    storage_raw.get("retention_enabled"), default_cfg.storage.retention_enabled
                ),
                max_saved_captures=_coerce_int(
                    storage_raw.get("max_saved_captures"),
                    default_cfg.storage.max_saved_captures,
                    minimum=1,
                ),
                max_storage_mb=_coerce_int(
                    storage_raw.get("max_storage_mb"),
                    default_cfg.storage.max_storage_mb,
                    minimum=1,
                ),
                retention_policy=policy,
                cleanup_on_startup=_coerce_bool(
                    storage_raw.get("cleanup_on_startup"), default_cfg.storage.cleanup_on_startup
                ),
                cleanup_after_save=_coerce_bool(
                    storage_raw.get("cleanup_after_save"), default_cfg.storage.cleanup_after_save
                ),
                auto_save_enabled=False,
                min_free_disk_mb=_coerce_int(
                    storage_raw.get("min_free_disk_mb"),
                    default_cfg.storage.min_free_disk_mb,
                    minimum=64,
                ),
            ),
            window_detection=WindowDetectionSettings(
                expected_process_names=_coerce_str_list(
                    win_raw.get("expected_process_names"),
                    default_cfg.window_detection.expected_process_names,
                ),
                expected_titles=_coerce_str_list(
                    win_raw.get("expected_titles"),
                    default_cfg.window_detection.expected_titles,
                ),
                excluded_processes=_coerce_str_list(
                    win_raw.get("excluded_processes"),
                    default_cfg.window_detection.excluded_processes,
                ),
            ),
            recognition=RecognitionSettings(
                default_threshold=float(rec_raw.get("default_threshold", 0.80))
                if isinstance(rec_raw.get("default_threshold"), (int, float))
                and 0.40 <= float(rec_raw.get("default_threshold")) <= 0.99
                else default_cfg.recognition.default_threshold,
                search_margin_px=_coerce_int(
                    rec_raw.get("search_margin_px"),
                    default_cfg.recognition.search_margin_px,
                    minimum=0,
                ),
                monitor_interval_ms=_coerce_int(
                    rec_raw.get("monitor_interval_ms"),
                    default_cfg.recognition.monitor_interval_ms,
                    minimum=500,
                ),
                diagnostic_wide_search=_coerce_bool(
                    rec_raw.get("diagnostic_wide_search"),
                    default_cfg.recognition.diagnostic_wide_search,
                ),
            ),
            ui=UiSettings(
                theme="dark",
                window_width=_coerce_int(
                    ui_raw.get("window_width"), default_cfg.ui.window_width, minimum=960
                ),
                window_height=_coerce_int(
                    ui_raw.get("window_height"), default_cfg.ui.window_height, minimum=680
                ),
                last_profile_id=(
                    str(ui_raw.get("last_profile_id")).strip() or None
                    if ui_raw.get("last_profile_id") is not None
                    else None
                ),
                max_log_lines=_coerce_int(
                    ui_raw.get("max_log_lines"), default_cfg.ui.max_log_lines, minimum=50
                ),
            ),
        )

    @staticmethod
    def _migrate_v1(data: dict[str, Any], default_cfg: AppConfig) -> AppConfig:
        """Migrate R0.1.0-A (v1) config into R0.1.0-A.1 (v2) without losing user prefs."""
        logger.info("Migrando configuração schema v1 -> v2.")
        ui_raw = data.get("ui") if isinstance(data.get("ui"), dict) else {}
        old_titles = _coerce_str_list(
            data.get("target_titles"), default_cfg.window_detection.expected_titles
        )
        merged_titles = list(dict.fromkeys([*DEFAULT_EXPECTED_TITLES, *old_titles]))
        return AppConfig(
            schema_version=SCHEMA_VERSION,
            storage=default_cfg.storage,
            window_detection=WindowDetectionSettings(
                expected_process_names=list(DEFAULT_EXPECTED_PROCESS_NAMES),
                expected_titles=merged_titles,
                excluded_processes=_coerce_str_list(
                    data.get("excluded_processes"),
                    default_cfg.window_detection.excluded_processes,
                ),
            ),
            ui=UiSettings(
                theme="dark",
                window_width=_coerce_int(
                    ui_raw.get("window_width"), default_cfg.ui.window_width, minimum=960
                ),
                window_height=_coerce_int(
                    ui_raw.get("window_height"), default_cfg.ui.window_height, minimum=680
                ),
                last_profile_id=(
                    str(ui_raw.get("last_profile_id")).strip() or None
                    if ui_raw.get("last_profile_id") is not None
                    else None
                ),
                max_log_lines=_coerce_int(
                    ui_raw.get("max_log_lines"), default_cfg.ui.max_log_lines, minimum=50
                ),
            ),
        )

    def save(self, config: AppConfig) -> None:
        """Persist configuration atomically with bounded retry on transient locks."""
        self.config_file.parent.mkdir(parents=True, exist_ok=True)
        payload = asdict(config)
        serialized = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"

        last_exc: OSError | None = None
        for attempt in range(3):
            temp_path: Path | None = None
            try:
                with tempfile.NamedTemporaryFile(
                    mode="w",
                    encoding="utf-8",
                    dir=self.config_file.parent,
                    prefix=".settings_",
                    suffix=".tmp",
                    delete=False,
                ) as tmp_file:
                    temp_path = Path(tmp_file.name)
                    tmp_file.write(serialized)
                    tmp_file.flush()
                    os.fsync(tmp_file.fileno())

                os.replace(temp_path, self.config_file)
                logger.debug("Configuração salva em %s", self.config_file)
                return
            except OSError as exc:
                last_exc = exc
                if temp_path is not None and temp_path.exists():
                    temp_path.unlink(missing_ok=True)
                if attempt < 2:
                    time.sleep(0.05)

        raise ConfigurationError(
            f"Não foi possível salvar a configuração: {last_exc}"
        ) from last_exc
