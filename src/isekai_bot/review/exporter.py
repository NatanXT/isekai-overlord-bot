"""Automated audit review ZIP exporter and integrity validator."""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import re
import subprocess
import sys
import zipfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from isekai_bot import APP_NAME, __version__
from isekai_bot.core.exceptions import ReviewExportError
from isekai_bot.core.paths import get_project_root

_RELEASE_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("GitHub Token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b")),
    ("GitHub Fine-Grained PAT", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b")),
    ("AWS Access Key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("Private Key", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----")),
)

_INCLUDED_ROOT_FILES: frozenset[str] = frozenset(
    {
        "pyproject.toml",
        "README.md",
        "CHANGELOG.md",
        "LICENSE",
        "AGENTS.md",
        "requirements.lock",
        ".gitignore",
        ".editorconfig",
        ".gitattributes",
    }
)
_INCLUDED_PREFIXES: tuple[str, ...] = (
    "src/",
    "tests/",
    "docs/",
    "scripts/",
    "config/",
    "packaging/",
)
_INCLUDED_EXACT_PATHS: frozenset[str] = frozenset({".vscode/settings.json"})
_EXCLUDED_DIR_NAMES: frozenset[str] = frozenset(
    {
        ".git",
        ".venv",
        "venv",
        "ENV",
        "env",
        "__pycache__",
        ".pytest_cache",
        ".ruff_cache",
        ".mypy_cache",
        "build",
        "dist",
    }
)
_ROOT_ONLY_EXCLUDED_DIRS: frozenset[str] = frozenset(
    {
        "captures",
        "protected",
        "logs",
        "review",
        "temp",
        "tmp",
        "metadata",
    }
)
_EXCLUDED_FILE_NAMES: frozenset[str] = frozenset(
    {".env", "settings.local.json", "Thumbs.db", ".DS_Store", "desktop.ini"}
)
_EXCLUDED_SUFFIXES: tuple[str, ...] = (".pyc", ".pyo", ".pyd", ".zip", ".log", ".coverage")


@dataclass(frozen=True, slots=True)
class ExportReviewOptions:
    """Configuration options for generating an audit review ZIP package."""

    release: str
    repo_root: Path | None = None
    output_dir: Path | None = None
    run_checks: bool = False


@dataclass(frozen=True, slots=True)
class ExportReviewResult:
    """Result metadata produced after exporting and validating a review ZIP."""

    zip_path: Path
    sha256_path: Path
    sha256: str
    file_count: int
    compressed_bytes: int
    validated: bool
    checks_passed: bool | None


def validate_release_id(release: str) -> str:
    """Validate release identifier against path traversal and unsafe characters."""
    cleaned = release.strip()
    if (
        not cleaned
        or ".." in cleaned
        or "/" in cleaned
        or "\\" in cleaned
        or not _RELEASE_PATTERN.match(cleaned)
    ):
        raise ReviewExportError(
            f"Identificador de release inválido: '{release}'. "
            "Use apenas letras, números, ponto, hífen e sublinhado."
        )
    return cleaned


def sanitize_text(text: str, repo_root: Path | None = None) -> str:
    """Redact user-specific home paths and repository paths from exported text."""
    sanitized = text
    home_dir = Path.home().resolve()
    home_variants = {
        str(home_dir),
        home_dir.as_posix(),
        str(home_dir).replace("\\", "\\\\"),
    }
    for variant in sorted(home_variants, key=len, reverse=True):
        if variant:
            sanitized = sanitized.replace(variant, "<USER_HOME>")

    if repo_root is not None:
        resolved_repo = repo_root.resolve()
        repo_variants = {
            str(resolved_repo),
            resolved_repo.as_posix(),
        }
        for variant in sorted(repo_variants, key=len, reverse=True):
            if variant and variant in sanitized:
                sanitized = sanitized.replace(variant, "<REPO_ROOT>")

    return sanitized


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _should_include(rel_posix: str) -> bool:
    parts = rel_posix.split("/")
    if len(parts) > 1 and parts[0] in _ROOT_ONLY_EXCLUDED_DIRS:
        return False
    if any(part in _EXCLUDED_DIR_NAMES for part in parts[:-1]):
        return False
    filename = parts[-1]
    if filename in _EXCLUDED_FILE_NAMES or filename.endswith(_EXCLUDED_SUFFIXES):
        return False
    if rel_posix in _INCLUDED_ROOT_FILES or rel_posix in _INCLUDED_EXACT_PATHS:
        return True
    return rel_posix.startswith(_INCLUDED_PREFIXES)


def collect_allowlisted_files(repo_root: Path) -> list[Path]:
    """Return sorted allowlisted repository files safe for review export."""
    resolved_root = repo_root.resolve()
    collected: list[Path] = []
    for file_path in sorted(resolved_root.rglob("*")):
        if not file_path.is_file() or file_path.is_symlink():
            continue
        rel_posix = file_path.relative_to(resolved_root).as_posix()
        if _should_include(rel_posix):
            collected.append(file_path)
    return collected


def _scan_for_secrets(rel_posix: str, text: str) -> None:
    for label, pattern in _SECRET_PATTERNS:
        if pattern.search(text):
            raise ReviewExportError(
                f"Exportação bloqueada: possível segredo ({label}) detectado em '{rel_posix}'."
            )


def _build_source_map(py_files: list[tuple[str, str]]) -> str:
    lines = ["# Mapa de Código-Fonte (`SOURCE_MAP.md`)", ""]
    for rel_posix, source in sorted(py_files):
        if not rel_posix.startswith("src/"):
            continue
        lines.append(f"## `{rel_posix}`")
        try:
            tree = ast.parse(source)
        except SyntaxError as exc:
            lines.append(f"- Erro de sintaxe ao analisar AST: {exc}")
            lines.append("")
            continue

        classes = [node.name for node in tree.body if isinstance(node, ast.ClassDef)]
        functions = [
            node.name
            for node in tree.body
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        ]
        if classes:
            lines.append(f"- **Classes:** {', '.join(f'`{c}`' for c in classes)}")
        if functions:
            lines.append(f"- **Funções:** {', '.join(f'`{f}`' for f in functions)}")
        if not classes and not functions:
            lines.append("- *(Módulo sem classes ou funções de nível superior)*")
        lines.append("")
    return "\n".join(lines)


def _build_source_bundle(text_files: list[tuple[str, str]], repo_root: Path) -> str:
    chunks: list[str] = []
    for rel_posix, content in sorted(text_files):
        sanitized = sanitize_text(content, repo_root)
        chunks.append(f"{'=' * 80}\nFILE: {rel_posix}\n{'=' * 80}\n{sanitized}\n")
    return "\n".join(chunks)


def _run_quality_checks(repo_root: Path) -> tuple[bool, str]:
    python_exe = sys.executable
    commands = [
        ("ruff check", [python_exe, "-m", "ruff", "check", "."]),
        ("ruff format --check", [python_exe, "-m", "ruff", "format", "--check", "."]),
        ("pytest --cov=isekai_bot", [python_exe, "-m", "pytest", "--cov=isekai_bot"]),
        ("pip check", [python_exe, "-m", "pip", "check"]),
    ]
    report_lines: list[str] = []
    all_passed = True
    for label, cmd in commands:
        proc = subprocess.run(
            cmd,
            cwd=str(repo_root),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        status = "APROVADO" if proc.returncode == 0 else f"REPROVADO (exit={proc.returncode})"
        if proc.returncode != 0:
            all_passed = False
        report_lines.append(f"### {label}: {status}")
        combined = (proc.stdout + "\n" + proc.stderr).strip()
        if combined:
            report_lines.append("```text")
            report_lines.append(sanitize_text(combined[-3000:], repo_root))
            report_lines.append("```")
        report_lines.append("")
    return all_passed, "\n".join(report_lines)


def _get_git_summary(repo_root: Path) -> str:
    if not (repo_root / ".git").exists():
        return "- Repositório Git não inicializado neste diretório."
    lines: list[str] = []
    for label, args in (
        ("Branch", ["git", "rev-parse", "--abbrev-ref", "HEAD"]),
        ("Commit", ["git", "rev-parse", "--short", "HEAD"]),
    ):
        proc = subprocess.run(
            args,
            cwd=str(repo_root),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        val = proc.stdout.strip() if proc.returncode == 0 else "indisponível"
        lines.append(f"- **{label}:** `{val}`")
    return "\n".join(lines)


def export_review_package(options: ExportReviewOptions) -> ExportReviewResult:
    """Collect allowlisted project files, generate audit metadata, and write validated ZIP."""
    release = validate_release_id(options.release)
    repo_root = (options.repo_root or get_project_root()).resolve()
    if not repo_root.is_dir():
        raise ReviewExportError(f"Diretório do repositório inválido: {repo_root}")

    output_dir = (options.output_dir or (repo_root / "review")).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)

    checks_passed: bool | None = None
    checks_report = "_Verificações automatizadas não executadas nesta exportação._"
    if options.run_checks:
        checks_passed, checks_report = _run_quality_checks(repo_root)

    collected_files: list[tuple[str, bytes]] = []
    text_files: list[tuple[str, str]] = []
    py_files: list[tuple[str, str]] = []

    for file_path in collect_allowlisted_files(repo_root):
        rel_posix = file_path.relative_to(repo_root).as_posix()

        raw_bytes = file_path.read_bytes()
        try:
            decoded = raw_bytes.decode("utf-8")
        except UnicodeDecodeError:
            collected_files.append((rel_posix, raw_bytes))
            continue

        _scan_for_secrets(rel_posix, decoded)
        sanitized_bytes = sanitize_text(decoded, repo_root).encode("utf-8")
        collected_files.append((rel_posix, sanitized_bytes))
        text_files.append((rel_posix, decoded))
        if rel_posix.endswith(".py"):
            py_files.append((rel_posix, decoded))

    if not collected_files:
        raise ReviewExportError("Nenhum arquivo elegível encontrado para exportação.")

    generated_at = datetime.now(UTC).isoformat()
    source_map = _build_source_map(py_files)
    source_bundle = _build_source_bundle(text_files, repo_root)
    delivery_report = "\n".join(
        [
            f"# Relatório Técnico de Entrega — {APP_NAME} ({release})",
            "",
            f"- **Release:** `{release}`",
            f"- **Versão do pacote:** `{__version__}`",
            f"- **Gerado em (UTC):** `{generated_at}`",
            _get_git_summary(repo_root),
            "",
            "## Verificações Automatizadas",
            "",
            checks_report,
        ]
    )

    extra_artifacts: list[tuple[str, bytes]] = [
        ("review/DELIVERY_REPORT.md", delivery_report.encode("utf-8")),
        ("review/SOURCE_MAP.md", source_map.encode("utf-8")),
        ("review/SOURCE_BUNDLE.txt", source_bundle.encode("utf-8")),
    ]

    all_entries = collected_files + extra_artifacts
    manifest_files = [
        {
            "path": rel_path,
            "size": len(data),
            "sha256": _sha256_bytes(data),
        }
        for rel_path, data in sorted(all_entries, key=lambda item: item[0])
    ]
    manifest_payload = {
        "app": APP_NAME,
        "release": release,
        "package_version": __version__,
        "generated_at_utc": generated_at,
        "checks_passed": checks_passed,
        "file_count": len(manifest_files) + 1,
        "files": manifest_files,
    }
    manifest_bytes = (json.dumps(manifest_payload, indent=2, ensure_ascii=False) + "\n").encode(
        "utf-8"
    )
    all_entries.append(("review/MANIFEST.json", manifest_bytes))

    zip_filename = f"isekai-overlord-bot_{release}_review.zip"
    zip_path = output_dir / zip_filename
    sha256_path = output_dir / f"{zip_filename}.sha256"

    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for rel_path, data in sorted(all_entries, key=lambda item: item[0]):
            zf.writestr(rel_path, data)

    validate_review_zip(zip_path)
    zip_sha256 = _sha256_file(zip_path)
    sha256_path.write_text(f"{zip_sha256}  {zip_filename}\n", encoding="utf-8")

    return ExportReviewResult(
        zip_path=zip_path,
        sha256_path=sha256_path,
        sha256=zip_sha256,
        file_count=len(all_entries),
        compressed_bytes=zip_path.stat().st_size,
        validated=True,
        checks_passed=checks_passed,
    )


def validate_review_zip(zip_path: Path) -> None:
    """Validate ZIP integrity, required review artifacts, and SHA-256 manifest entries."""
    if not zip_path.exists():
        raise ReviewExportError(f"Arquivo ZIP não encontrado: {zip_path}")

    with zipfile.ZipFile(zip_path, "r") as zf:
        corrupted = zf.testzip()
        if corrupted is not None:
            raise ReviewExportError(f"Entrada corrompida no ZIP: {corrupted}")

        names = set(zf.namelist())
        required = {
            "review/DELIVERY_REPORT.md",
            "review/SOURCE_MAP.md",
            "review/SOURCE_BUNDLE.txt",
            "review/MANIFEST.json",
        }
        missing = sorted(required - names)
        if missing:
            raise ReviewExportError(f"Artefatos obrigatórios ausentes no ZIP: {', '.join(missing)}")

        manifest = json.loads(zf.read("review/MANIFEST.json").decode("utf-8"))
        for entry in manifest.get("files", []):
            rel_path = entry["path"]
            if rel_path not in names:
                raise ReviewExportError(f"Arquivo listado no manifesto ausente no ZIP: {rel_path}")
            actual_hash = _sha256_bytes(zf.read(rel_path))
            if actual_hash != entry["sha256"]:
                raise ReviewExportError(f"Divergência de SHA-256 no ZIP para: {rel_path}")


def _main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Exporta pacote ZIP de auditoria.")
    parser.add_argument("--release", required=True, help="Identificador da release.")
    parser.add_argument("--output-dir", default=None, help="Diretório de saída do ZIP.")
    parser.add_argument(
        "--run-checks",
        action="store_true",
        help="Executa ruff, pytest e pip check antes de empacotar.",
    )
    args = parser.parse_args(argv)

    out_dir = Path(args.output_dir) if args.output_dir else None
    result = export_review_package(
        ExportReviewOptions(
            release=args.release,
            output_dir=out_dir,
            run_checks=bool(args.run_checks),
        )
    )
    print(f"ZIP_PATH={result.zip_path}")
    print(f"SHA256_PATH={result.sha256_path}")
    print(f"SHA256={result.sha256}")
    print(f"FILE_COUNT={result.file_count}")
    print(f"COMPRESSED_BYTES={result.compressed_bytes}")
    print(f"VALIDATED={result.validated}")
    if result.checks_passed is not None:
        print(f"CHECKS_PASSED={result.checks_passed}")
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
