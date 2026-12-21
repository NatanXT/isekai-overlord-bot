"""Local filesystem path resolution and directory safety validation."""

from __future__ import annotations

import contextlib
import json
import os
import shutil
import stat
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from platformdirs import user_data_dir

APP_DATA_FOLDER_NAME = "IsekaiOverlordBot"
DATA_ROOT_MARKER_FILENAME = ".isekai_bot_data_root.json"
FILE_ATTRIBUTE_REPARSE_POINT = 0x0400

DATA_SUBDIRECTORIES: tuple[str, ...] = (
    "captures",
    "protected",
    "logs",
    "review",
    "temp",
    "metadata",
    "calibration",
    "calibration/profiles",
    "calibration/templates",
    "calibration/references",
)


@dataclass(frozen=True, slots=True)
class AppPaths:
    """Resolved bootstrap and data-root application directories."""

    bootstrap_dir: Path
    config_file: Path
    data_root: Path
    captures_dir: Path
    protected_dir: Path
    logs_dir: Path
    review_dir: Path
    temp_dir: Path
    metadata_dir: Path
    calibration_dir: Path
    calibration_profiles_dir: Path
    calibration_templates_dir: Path
    calibration_references_dir: Path


@dataclass(frozen=True, slots=True)
class PathValidationResult:
    """Outcome of validating a candidate data-root directory."""

    is_valid: bool
    resolved_path: Path | None
    reason: str
    free_bytes: int = 0

    @property
    def free_mb(self) -> float:
        return round(self.free_bytes / (1024 * 1024), 1)


def get_project_root() -> Path:
    """Return the repository root when running from source."""
    return Path(__file__).resolve().parents[3]


def get_default_bootstrap_dir() -> Path:
    """Return stable bootstrap directory independent of custom data_root."""
    return Path(user_data_dir(APP_DATA_FOLDER_NAME, appauthor=False)).resolve()


def is_reparse_or_symlink(path: Path) -> bool:
    """Return True if path (or an existing file/dir) is a symlink or Windows junction/reparse point."""
    try:
        if path.is_symlink():
            return True
        if path.exists():
            st = os.lstat(path)
            if stat.S_ISLNK(st.st_mode):
                return True
            attrs = getattr(st, "st_file_attributes", 0)
            if attrs & FILE_ATTRIBUTE_REPARSE_POINT:
                return True
    except OSError:
        return True
    return False


def has_reparse_ancestor(path: Path) -> bool:
    """Check path and existing parents for symlinks or Windows junctions."""
    current = path
    while True:
        if current.exists() and is_reparse_or_symlink(current):
            return True
        if current.parent == current:
            break
        current = current.parent
    return False


def _is_forbidden_system_or_app_dir(candidate: Path, repo_root: Path | None) -> str | None:
    """Return a reason string if candidate is a drive root, system dir, Steam, game, or repo dir."""
    if candidate == Path(candidate.anchor) or len(candidate.parts) <= 1:
        return "A raiz da unidade não pode ser usada como diretório de dados."

    if repo_root is not None:
        resolved_repo = repo_root.resolve()
        if candidate == resolved_repo or resolved_repo in candidate.parents:
            return (
                "O diretório do repositório do projeto não pode ser usado como diretório de dados."
            )
        if candidate in resolved_repo.parents:
            return "Um diretório pai do repositório não pode ser usado como diretório de dados."

    env_roots = [
        os.environ.get("SYSTEMROOT", r"C:\Windows"),
        os.environ.get("PROGRAMFILES", r"C:\Program Files"),
        os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)"),
        os.environ.get("PROGRAMDATA", r"C:\ProgramData"),
    ]
    for raw_root in env_roots:
        if not raw_root:
            continue
        sys_path = Path(raw_root).resolve()
        if candidate == sys_path or sys_path in candidate.parents:
            return f"Diretório protegido do sistema não permitido: {sys_path}"

    # Check Steam or game directories in path or parents
    for ancestor in (candidate, *candidate.parents):
        name_lower = ancestor.name.lower()
        if (ancestor / "steam.exe").exists() or (ancestor / "steamapps").exists():
            return "Diretórios da Steam não podem ser usados como diretório de dados."
        if (ancestor / "IsekaiWaifuOverlord.exe").exists():
            return "O diretório de instalação do jogo não pode ser usado como diretório de dados."
        if name_lower in {"steam", "steamapps", "common"} and (
            (ancestor / "steam.exe").exists() or (ancestor / "Isekai Waifu Overlord").exists()
        ):
            return "Diretórios da biblioteca Steam não podem ser usados."

    return None


def validate_data_root_path(
    raw_path: str | Path,
    repo_root: Path | None = None,
    extra_forbidden: Sequence[Path] = (),
) -> PathValidationResult:
    """Strictly validate a user-chosen data root before creating or writing anything."""
    text = str(raw_path).strip()
    if not text:
        return PathValidationResult(False, None, "Caminho vazio não é permitido.")

    try:
        candidate = Path(text).expanduser().resolve(strict=False)
    except (OSError, ValueError) as exc:
        return PathValidationResult(False, None, f"Caminho inválido: {exc}")

    if has_reparse_ancestor(candidate):
        return PathValidationResult(
            False,
            None,
            "Links simbólicos ou junctions do Windows não são permitidos no diretório de dados.",
        )

    effective_repo = repo_root if repo_root is not None else get_project_root()
    forbidden_reason = _is_forbidden_system_or_app_dir(candidate, effective_repo)
    if forbidden_reason:
        return PathValidationResult(False, None, forbidden_reason)

    for forbidden in extra_forbidden:
        f_res = forbidden.resolve(strict=False)
        if candidate == f_res or f_res in candidate.parents:
            return PathValidationResult(False, None, f"Diretório não permitido: {f_res}")

    # Verify write permission safely without leaving junk behind
    created_probe_dir = False
    probe_target = candidate if candidate.exists() else None
    try:
        if probe_target is None:
            # Find nearest existing parent to verify writeability, or create candidate if safe
            candidate.mkdir(parents=True, exist_ok=True)
            created_probe_dir = True
        probe_file = candidate / f".isekai_write_probe_{uuid.uuid4().hex[:8]}.tmp"
        probe_file.write_text("ok", encoding="utf-8")
        probe_file.unlink(missing_ok=True)
    except OSError as exc:
        if created_probe_dir:
            with contextlib.suppress(OSError):
                candidate.rmdir()
        return PathValidationResult(False, None, f"Sem permissão de escrita em {candidate}: {exc}")

    try:
        usage = shutil.disk_usage(candidate)
        free_bytes = int(usage.free)
    except OSError:
        free_bytes = 0

    return PathValidationResult(
        is_valid=True,
        resolved_path=candidate,
        reason="Diretório válido e gravável.",
        free_bytes=free_bytes,
    )


def resolve_app_paths(
    bootstrap_dir: Path | None = None,
    data_root: Path | str | None = None,
) -> AppPaths:
    """Resolve bootstrap config path and data-root subdirectories."""
    resolved_bootstrap = (
        bootstrap_dir.expanduser().resolve()
        if bootstrap_dir is not None
        else get_default_bootstrap_dir()
    )
    resolved_data_root = (
        Path(data_root).expanduser().resolve()
        if data_root is not None and str(data_root).strip()
        else resolved_bootstrap
    )
    calibration_dir = resolved_data_root / "calibration"
    return AppPaths(
        bootstrap_dir=resolved_bootstrap,
        config_file=resolved_bootstrap / "settings.json",
        data_root=resolved_data_root,
        captures_dir=resolved_data_root / "captures",
        protected_dir=resolved_data_root / "protected",
        logs_dir=resolved_data_root / "logs",
        review_dir=resolved_data_root / "review",
        temp_dir=resolved_data_root / "temp",
        metadata_dir=resolved_data_root / "metadata",
        calibration_dir=calibration_dir,
        calibration_profiles_dir=calibration_dir / "profiles",
        calibration_templates_dir=calibration_dir / "templates",
        calibration_references_dir=calibration_dir / "references",
    )


def ensure_directories(paths: AppPaths, write_marker: bool = True) -> None:
    """Create bootstrap and data-root subdirectories and write ownership marker."""
    paths.bootstrap_dir.mkdir(parents=True, exist_ok=True)
    for directory in (
        paths.data_root,
        paths.captures_dir,
        paths.protected_dir,
        paths.logs_dir,
        paths.review_dir,
        paths.temp_dir,
        paths.metadata_dir,
        paths.calibration_dir,
        paths.calibration_profiles_dir,
        paths.calibration_templates_dir,
        paths.calibration_references_dir,
    ):
        directory.mkdir(parents=True, exist_ok=True)

    if write_marker:
        marker_path = paths.metadata_dir / DATA_ROOT_MARKER_FILENAME
        if not marker_path.exists():
            payload = {
                "product": APP_DATA_FOLDER_NAME,
                "created_at": datetime.now().isoformat(timespec="seconds"),
            }
            marker_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
