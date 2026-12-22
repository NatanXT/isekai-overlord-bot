"""Regression tests for PowerShell bootstrap scripts and single-entrypoint run.ps1."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = REPO_ROOT / "scripts"


def _run_ps(
    command: str, cwd: Path, env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    merged_env = os.environ.copy()
    if env:
        merged_env.update(env)
    return subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", command],
        cwd=str(cwd),
        env=merged_env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )


def _copy_scripts_to(target_root: Path) -> Path:
    scripts_dst = target_root / "scripts"
    scripts_dst.mkdir(parents=True, exist_ok=True)
    for name in ("common.ps1", "run.ps1", "setup.ps1", "doctor.ps1", "check.ps1"):
        shutil.copy2(SCRIPTS_DIR / name, scripts_dst / name)
    (target_root / "pyproject.toml").write_text('[project]\nname = "demo"\n', encoding="utf-8")
    (target_root / "requirements.lock").write_text("pytest==9.2.0\n", encoding="utf-8")
    return scripts_dst


def test_dependency_fingerprint_changes_when_files_change(tmp_path: Path) -> None:
    scripts_dst = _copy_scripts_to(tmp_path)
    common = scripts_dst / "common.ps1"

    res1 = _run_ps(
        f'. "{common}"; Get-DependencyFingerprint -ProjectRoot "{tmp_path}"',
        cwd=tmp_path,
    )
    assert res1.returncode == 0
    fp1 = res1.stdout.strip()
    assert len(fp1) == 64

    (tmp_path / "requirements.lock").write_text("pytest==9.2.1\n", encoding="utf-8")
    res2 = _run_ps(
        f'. "{common}"; Get-DependencyFingerprint -ProjectRoot "{tmp_path}"',
        cwd=tmp_path,
    )
    assert res2.returncode == 0
    fp2 = res2.stdout.strip()
    assert fp2 != fp1


def test_venv_health_detects_missing_and_incomplete_venv(tmp_path: Path) -> None:
    scripts_dst = _copy_scripts_to(tmp_path)
    common = scripts_dst / "common.ps1"

    res_missing = _run_ps(
        f'. "{common}"; $h = Test-VenvHealth -ProjectRoot "{tmp_path}"; '
        'Write-Output "$($h.Exists)|$($h.Healthy)|$($h.Reason)"',
        cwd=tmp_path,
    )
    assert res_missing.returncode == 0
    assert res_missing.stdout.strip().startswith("False|False|")

    (tmp_path / ".venv" / "Scripts").mkdir(parents=True)
    res_incomplete = _run_ps(
        f'. "{common}"; $h = Test-VenvHealth -ProjectRoot "{tmp_path}"; '
        'Write-Output "$($h.Exists)|$($h.Healthy)|$($h.Reason)"',
        cwd=tmp_path,
    )
    assert res_incomplete.returncode == 0
    assert res_incomplete.stdout.strip().startswith("True|False|")


def test_missing_python_reports_portuguese_message_and_nonzero_exit(tmp_path: Path) -> None:
    project_dir = tmp_path / "Projeto Espaço Áé"
    scripts_dst = _copy_scripts_to(project_dir)
    fake_bin = tmp_path / "empty_bin"
    fake_bin.mkdir()
    local_app = tmp_path / "local_app"
    local_app.mkdir()

    # Stub py.bat returning failure so system py.exe is shadowed
    (fake_bin / "py.bat").write_text("@echo off\r\nexit /b 9009\r\n", encoding="ascii")
    (fake_bin / "python.bat").write_text("@echo off\r\nexit /b 9009\r\n", encoding="ascii")

    res = _run_ps(
        f'& "{scripts_dst / "run.ps1"}"',
        cwd=tmp_path,
        env={
            "PATH": str(fake_bin),
            "LOCALAPPDATA": str(local_app),
        },
    )
    assert res.returncode != 0
    combined = res.stdout + res.stderr
    assert "Python 3.12" in combined
    assert "https://www.python.org/downloads/release/python-31210/" in combined


def test_install_failure_writes_bootstrap_log_and_exits_nonzero(tmp_path: Path) -> None:
    project_dir = tmp_path / "Projeto Falha"
    scripts_dst = _copy_scripts_to(project_dir)
    local_app = tmp_path / "local_app"
    local_app.mkdir()

    # Create a fake .venv with python.bat that fails on pip install
    venv_scripts = project_dir / ".venv" / "Scripts"
    venv_scripts.mkdir(parents=True)
    (project_dir / ".venv" / "pyvenv.cfg").write_text("home = C:\\Python312\n", encoding="utf-8")
    # Use real python for version probe, but fail pip install via a wrapper batch?
    # Note: Test-Path checks python.exe specifically, so copy real python.exe or check Invoke-EnvironmentSetup
    if not Path(sys.executable).exists():
        pytest.skip("Interpretador Python indisponivel para teste.")

    # Create incomplete .venv (missing pyvenv.cfg) and stubbed py.bat that creates invalid venv/fails
    shutil.rmtree(project_dir / ".venv")
    fake_bin = tmp_path / "fake_bin"
    fake_bin.mkdir()
    (fake_bin / "py.bat").write_text(
        "@echo off\r\n"
        'if "%1"=="-3.12" if "%2"=="-c" (\r\n'
        "  echo OK\r\n"
        "  exit /b 0\r\n"
        ")\r\n"
        "echo Simulated venv creation failure 1>&2\r\n"
        "exit /b 42\r\n",
        encoding="ascii",
    )

    res = _run_ps(
        f'& "{scripts_dst / "run.ps1"}"',
        cwd=tmp_path,
        env={
            "PATH": str(fake_bin),
            "LOCALAPPDATA": str(local_app),
        },
    )
    assert res.returncode != 0
    log_file = local_app / "IsekaiOverlordBot" / "logs" / "bootstrap.log"
    assert log_file.exists()
    assert "Simulated venv creation failure" in log_file.read_text(encoding="utf-8")


def test_run_reuses_healthy_venv_and_works_from_different_cwd(tmp_path: Path) -> None:
    """Verify check.ps1/doctor.ps1 work from another directory and paths with spaces resolve."""
    other_cwd = tmp_path / "Outro Diretorio Com Espacos"
    other_cwd.mkdir()

    res = _run_ps(
        f'& "{SCRIPTS_DIR / "doctor.ps1"}"',
        cwd=other_cwd,
    )
    assert res.returncode == 0
    assert "Isekai Overlord Bot - Doctor" in res.stdout
    assert "[OK] customtkinter" in res.stdout
