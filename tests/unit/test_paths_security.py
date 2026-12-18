"""Unit tests for data_root path validation and directory security."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from isekai_bot.core.paths import (
    DATA_ROOT_MARKER_FILENAME,
    ensure_directories,
    resolve_app_paths,
    validate_data_root_path,
)


def test_valid_custom_directory_with_spaces_and_unicode(tmp_path: Path) -> None:
    target = tmp_path / "Pasta Diagnóstico Bot"
    res = validate_data_root_path(target, repo_root=tmp_path / "repo")

    assert res.is_valid is True
    assert res.resolved_path == target.resolve()
    assert res.free_bytes > 0

    paths = resolve_app_paths(bootstrap_dir=tmp_path / "boot", data_root=target)
    ensure_directories(paths)
    for sub in (
        paths.captures_dir,
        paths.protected_dir,
        paths.logs_dir,
        paths.review_dir,
        paths.temp_dir,
        paths.metadata_dir,
    ):
        assert sub.is_dir()
    assert (paths.metadata_dir / DATA_ROOT_MARKER_FILENAME).is_file()


def test_rejects_empty_and_drive_root_paths(tmp_path: Path) -> None:
    assert validate_data_root_path("", repo_root=tmp_path).is_valid is False
    anchor = Path(tmp_path.anchor)
    res = validate_data_root_path(anchor, repo_root=tmp_path)
    assert res.is_valid is False


def test_rejects_repository_and_system_directories(tmp_path: Path) -> None:
    repo = tmp_path / "isekai-overlord-bot"
    repo.mkdir()
    assert validate_data_root_path(repo, repo_root=repo).is_valid is False
    assert validate_data_root_path(repo / "sub", repo_root=repo).is_valid is False

    sys_root = Path(os.environ.get("SYSTEMROOT", r"C:\Windows"))
    assert validate_data_root_path(sys_root, repo_root=repo).is_valid is False


def test_rejects_steam_and_game_directories(tmp_path: Path) -> None:
    steam_dir = tmp_path / "Steam"
    steam_dir.mkdir()
    (steam_dir / "steam.exe").write_text("", encoding="utf-8")
    assert (
        validate_data_root_path(steam_dir / "data", repo_root=tmp_path / "repo").is_valid is False
    )

    game_dir = tmp_path / "GameInstall"
    game_dir.mkdir()
    (game_dir / "IsekaiWaifuOverlord.exe").write_text("", encoding="utf-8")
    assert validate_data_root_path(game_dir, repo_root=tmp_path / "repo").is_valid is False


def test_rejects_symlink_or_reparse_point(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    target = tmp_path / "Data"
    monkeypatch.setattr("isekai_bot.core.paths.has_reparse_ancestor", lambda _p: True)
    res = validate_data_root_path(target, repo_root=tmp_path / "repo")
    assert res.is_valid is False


def test_preserves_preexisting_files_in_selected_folder(tmp_path: Path) -> None:
    custom = tmp_path / "UserFolder"
    custom.mkdir()
    preexisting = custom / "important_notes.txt"
    preexisting.write_text("keep me", encoding="utf-8")

    paths = resolve_app_paths(bootstrap_dir=tmp_path / "boot", data_root=custom)
    ensure_directories(paths)

    assert preexisting.read_text(encoding="utf-8") == "keep me"
