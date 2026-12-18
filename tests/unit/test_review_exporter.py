"""Unit tests for the automated audit review ZIP exporter."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

import pytest

from isekai_bot.core.exceptions import ReviewExportError
from isekai_bot.review.exporter import (
    ExportReviewOptions,
    export_review_package,
    sanitize_text,
    validate_release_id,
    validate_review_zip,
)


def _create_mini_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    (repo / "src" / "isekai_bot").mkdir(parents=True)
    (repo / "tests").mkdir()
    (repo / "docs").mkdir()
    (repo / "scripts").mkdir()
    (repo / ".venv" / "Scripts").mkdir(parents=True)
    (repo / ".git").mkdir()
    (repo / "__pycache__").mkdir()
    (repo / "captures").mkdir()

    (repo / "pyproject.toml").write_text('[project]\nname="x"\n', encoding="utf-8")
    (repo / "README.md").write_text("# Test\n", encoding="utf-8")
    (repo / "src" / "isekai_bot" / "mod.py").write_text(
        '"""Sample module."""\n\nclass Sample:\n    pass\n\ndef hello() -> str:\n    return "ok"\n',
        encoding="utf-8",
    )
    (repo / "tests" / "test_sample.py").write_text(
        "def test_ok():\n    assert True\n", encoding="utf-8"
    )
    (repo / ".venv" / "Scripts" / "python.exe").write_bytes(b"bin")
    (repo / ".git" / "HEAD").write_text("ref: refs/heads/dev\n", encoding="utf-8")
    (repo / "__pycache__" / "mod.pyc").write_bytes(b"pyc")
    (repo / "captures" / "secret_cap.png").write_bytes(b"png")
    (repo / ".env").write_text("SECRET=123\n", encoding="utf-8")
    return repo


def test_export_review_package_includes_allowlisted_and_excludes_forbidden(tmp_path: Path) -> None:
    repo = _create_mini_repo(tmp_path)
    out_dir = tmp_path / "out_review"

    result = export_review_package(
        ExportReviewOptions(
            release="R0.1.0-A.1",
            repo_root=repo,
            output_dir=out_dir,
            run_checks=False,
        )
    )

    assert result.validated is True
    assert result.zip_path.exists()
    assert result.sha256_path.exists()

    with zipfile.ZipFile(result.zip_path, "r") as zf:
        names = set(zf.namelist())
        assert "src/isekai_bot/mod.py" in names
        assert "review/DELIVERY_REPORT.md" in names
        assert "review/SOURCE_MAP.md" in names
        assert "review/SOURCE_BUNDLE.txt" in names
        assert "review/MANIFEST.json" in names
        assert not any(
            n.startswith(".venv/") or n.startswith(".git/") or n.startswith("captures/")
            for n in names
        )
        assert ".env" not in names

        source_map = zf.read("review/SOURCE_MAP.md").decode("utf-8")
        assert "Sample" in source_map
        assert "hello" in source_map

        manifest = json.loads(zf.read("review/MANIFEST.json").decode("utf-8"))
        assert manifest["release"] == "R0.1.0-A.1"

    validate_review_zip(result.zip_path)


def test_rejects_release_path_traversal() -> None:
    with pytest.raises(ReviewExportError):
        validate_release_id("../evil")
    with pytest.raises(ReviewExportError):
        validate_release_id("R0.1/bad")


def test_blocks_export_when_secret_token_present(tmp_path: Path) -> None:
    repo = _create_mini_repo(tmp_path)
    (repo / "src" / "isekai_bot" / "leak.py").write_text(
        'TOKEN = "' + "ghp_" + ("1234567890" * 3) + '"\n', encoding="utf-8"
    )
    with pytest.raises(ReviewExportError):
        export_review_package(
            ExportReviewOptions(
                release="R0.1.0-A.1",
                repo_root=repo,
                output_dir=tmp_path / "out",
                run_checks=False,
            )
        )


def test_sanitize_text_redacts_home_path(tmp_path: Path) -> None:
    home = str(Path.home())
    sanitized = sanitize_text(f"Path: {home}\\secret\\file.txt", tmp_path)
    assert home not in sanitized
    assert "<USER_HOME>" in sanitized
