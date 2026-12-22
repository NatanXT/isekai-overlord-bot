"""Managed capture persistence, ownership tracking, protection, and FIFO retention."""

from __future__ import annotations

import contextlib
import hashlib
import json
import logging
import os
import re
import shutil
import sys
import tempfile
import threading
import time
import uuid
from collections.abc import Iterator
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path

from isekai_bot.core.config import StorageSettings
from isekai_bot.core.exceptions import (
    CaptureError,
    StorageCapacityError,
    StorageError,
    StoragePathUnsafeError,
)
from isekai_bot.core.paths import AppPaths, has_reparse_ancestor, is_reparse_or_symlink
from isekai_bot.vision.image_models import CaptureResult

logger = logging.getLogger(__name__)

MANIFEST_FILENAME = "captures_manifest.json"
MANIFEST_SCHEMA_VERSION = 1
STORAGE_LOCK_FILENAME = ".storage.lock"
OWNED_TEMPS_FILENAME = ".bot_owned_temps.json"
TEMP_PREFIX = ".isekai_cap_"
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
DEFAULT_TEMP_MIN_AGE_SEC = 300.0
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


@dataclass(slots=True)
class ManagedCaptureEntry:
    """Metadata record for a bot-owned PNG capture."""

    capture_id: str
    filename: str
    rel_path: str
    created_at: str
    size_bytes: int
    sha256: str
    protected: bool
    width: int
    height: int
    window_title: str
    process_name: str
    session_id: str | None = None
    context: str = "general"
    capture_backend: str = "MSS"


@dataclass(frozen=True, slots=True)
class CleanupPlan:
    """Preview of eligible temporary files to be removed."""

    eligible_ids: tuple[str, ...]
    file_count: int
    bytes_to_free: int
    target_directory: Path


@dataclass(frozen=True, slots=True)
class CleanupResult:
    """Outcome of a retention or manual cleanup run."""

    removed_count: int
    freed_bytes: int
    failed_count: int
    summary: str
    limits_satisfied: bool = True


@dataclass(frozen=True, slots=True)
class StorageStats:
    """Real-time storage usage and policy diagnostics."""

    data_root: Path
    temporary_count: int
    protected_count: int
    temporary_bytes: int
    protected_bytes: int
    total_dir_bytes: int
    free_disk_bytes: int
    max_saved_captures: int
    max_storage_mb: int
    min_free_disk_mb: int
    retention_enabled: bool
    last_cleanup_at: str | None
    last_cleanup_summary: str | None


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _is_valid_managed_filename(filename: str) -> bool:
    if not filename or filename in {".", ".."}:
        return False
    if "/" in filename or "\\" in filename or ":" in filename or "\x00" in filename:
        return False
    if Path(filename).name != filename:
        return False
    return filename.lower().endswith(".png")


def _try_acquire_os_lock(fd: int) -> bool:
    """Acquire non-blocking OS-level file lock (auto-released by OS on process crash)."""
    if sys.platform == "win32":
        import msvcrt

        try:
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            return True
        except OSError:
            return False
    else:
        import fcntl

        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except OSError:
            return False


def _release_os_lock(fd: int) -> None:
    if sys.platform == "win32":
        import msvcrt

        with contextlib.suppress(OSError):
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
    else:
        import fcntl

        with contextlib.suppress(OSError):
            fcntl.flock(fd, fcntl.LOCK_UN)


class CaptureStorageManager:
    """Manages PNG capture persistence, protection, and FIFO retention safely."""

    def __init__(self, paths: AppPaths, settings: StorageSettings) -> None:
        self._paths = paths
        self._settings = settings
        self._lock = threading.RLock()
        self._active_temp_files: set[Path] = set()
        self._last_cleanup_at: str | None = None
        self._last_cleanup_summary: str | None = None

    @property
    def paths(self) -> AppPaths:
        return self._paths

    @property
    def settings(self) -> StorageSettings:
        return self._settings

    def update_settings(self, settings: StorageSettings) -> None:
        with self._lock:
            self._settings = settings

    @property
    def manifest_path(self) -> Path:
        return self._paths.metadata_dir / MANIFEST_FILENAME

    @contextlib.contextmanager
    def _storage_lock(self, timeout_sec: float = 5.0) -> Iterator[None]:
        """Serialize storage mutations across threads (RLock) and processes (OS lock)."""
        with self._lock:
            self._paths.metadata_dir.mkdir(parents=True, exist_ok=True)
            lock_file = self._paths.metadata_dir / STORAGE_LOCK_FILENAME
            if is_reparse_or_symlink(lock_file):
                raise StoragePathUnsafeError("Arquivo de lock redirecionado por link/junction.")

            fd = os.open(str(lock_file), os.O_CREAT | os.O_RDWR)
            locked = False
            try:
                deadline = time.monotonic() + timeout_sec
                while True:
                    if _try_acquire_os_lock(fd):
                        locked = True
                        break
                    if time.monotonic() >= deadline:
                        raise StorageError("Armazenamento ocupado por outra operação simultânea.")
                    time.sleep(0.05)

                with contextlib.suppress(OSError):
                    os.ftruncate(fd, 0)
                    os.lseek(fd, 0, os.SEEK_SET)
                    os.write(fd, f"{os.getpid()}\n".encode("ascii"))

                yield
            finally:
                if locked:
                    _release_os_lock(fd)
                with contextlib.suppress(OSError):
                    os.close(fd)

    def _validate_managed_target(self, target: Path, expected_parent: Path) -> None:
        """Verify target is strictly inside expected_parent and free of reparse points."""
        if has_reparse_ancestor(expected_parent) or is_reparse_or_symlink(target):
            raise StoragePathUnsafeError(
                f"Caminho inseguro ou redirecionado por link/junction: {target}"
            )
        resolved_parent = expected_parent.resolve()
        resolved_target = target.resolve(strict=False)
        if resolved_target.parent != resolved_parent:
            raise StoragePathUnsafeError(
                f"Arquivo fora do diretório autorizado ({resolved_parent}): {resolved_target}"
            )

    def _verify_entry_content_identity(
        self,
        entry: ManagedCaptureEntry,
        target: Path,
        expected_parent: Path,
    ) -> tuple[bool, str]:
        """Revalidate path, file type, size, and SHA-256 immediately before mutation/deletion."""
        self._validate_managed_target(target, expected_parent)
        if not target.exists():
            return (False, "Arquivo ausente no disco.")
        if not target.is_file():
            return (False, "Alvo não é um arquivo regular.")
        actual_size = target.stat().st_size
        if actual_size != entry.size_bytes:
            return (
                False,
                f"Tamanho divergente (esperado {entry.size_bytes} B, encontrado {actual_size} B).",
            )
        actual_hash = _sha256_file(target)
        if actual_hash != entry.sha256:
            return (False, "SHA-256 divergente do registro original no manifesto.")
        return (True, "OK")

    def _load_manifest_unlocked(self) -> list[ManagedCaptureEntry]:
        if not self.manifest_path.exists():
            return []
        try:
            raw = json.loads(self.manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            logger.error("Manifesto de capturas corrompido em %s: %s", self.manifest_path, exc)
            backup = self.manifest_path.with_suffix(".corrupt.json")
            with contextlib.suppress(OSError):
                os.replace(self.manifest_path, backup)
            return []

        if not isinstance(raw, dict) or raw.get("schema_version") != MANIFEST_SCHEMA_VERSION:
            return []
        entries_raw = raw.get("captures")
        if not isinstance(entries_raw, list):
            return []

        entries: list[ManagedCaptureEntry] = []
        seen_ids: set[str] = set()
        seen_paths: set[str] = set()

        for item in entries_raw:
            if not isinstance(item, dict):
                continue
            try:
                capture_id = str(item["capture_id"]).strip()
                filename = str(item["filename"]).strip()
                protected = item["protected"]
                if not isinstance(protected, bool):
                    continue
                size_bytes = int(item["size_bytes"])
                width = int(item["width"])
                height = int(item["height"])
                sha256 = str(item["sha256"]).strip().lower()
                rel_path = str(item["rel_path"]).strip()
                expected_rel = f"protected/{filename}" if protected else f"captures/{filename}"

                if (
                    not capture_id
                    or capture_id in seen_ids
                    or not _is_valid_managed_filename(filename)
                    or rel_path != expected_rel
                    or rel_path in seen_paths
                    or size_bytes <= 0
                    or width <= 0
                    or height <= 0
                    or not _SHA256_RE.match(sha256)
                ):
                    logger.warning("Registro inválido ignorado no manifesto: %r", item)
                    continue

                seen_ids.add(capture_id)
                seen_paths.add(rel_path)
                entries.append(
                    ManagedCaptureEntry(
                        capture_id=capture_id,
                        filename=filename,
                        rel_path=rel_path,
                        created_at=str(item["created_at"]),
                        size_bytes=size_bytes,
                        sha256=sha256,
                        protected=protected,
                        width=width,
                        height=height,
                        window_title=str(item.get("window_title", "")),
                        process_name=str(item.get("process_name", "")),
                        session_id=item.get("session_id"),
                        context=str(item.get("context", "general") or "general"),
                        capture_backend=str(item.get("capture_backend", "MSS") or "MSS"),
                    )
                )
            except (KeyError, TypeError, ValueError):
                continue
        return entries

    def _save_manifest_unlocked(self, entries: list[ManagedCaptureEntry]) -> None:
        self._paths.metadata_dir.mkdir(parents=True, exist_ok=True)
        payload = {
            "schema_version": MANIFEST_SCHEMA_VERSION,
            "updated_at": datetime.now().isoformat(timespec="seconds"),
            "captures": [asdict(e) for e in entries],
        }
        serialized = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
        tmp_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=self._paths.metadata_dir,
                prefix=".manifest_",
                suffix=".tmp",
                delete=False,
            ) as tmp:
                tmp_path = Path(tmp.name)
                tmp.write(serialized)
                tmp.flush()
                os.fsync(tmp.fileno())
            os.replace(tmp_path, self.manifest_path)
        except OSError as exc:
            if tmp_path is not None:
                tmp_path.unlink(missing_ok=True)
            raise StorageError(f"Falha ao salvar manifesto de capturas: {exc}") from exc

    def _resolve_entry_path(self, entry: ManagedCaptureEntry) -> Path:
        base = self._paths.protected_dir if entry.protected else self._paths.captures_dir
        return base / entry.filename

    def _reconcile_unlocked(self, entries: list[ManagedCaptureEntry]) -> list[ManagedCaptureEntry]:
        """Drop manifest records whose files no longer exist; never delete unknown files."""
        valid: list[ManagedCaptureEntry] = []
        changed = False
        for entry in entries:
            target = self._resolve_entry_path(entry)
            if target.exists() and target.is_file() and not is_reparse_or_symlink(target):
                valid.append(entry)
            else:
                changed = True
                logger.info("Removendo registro órfão do manifesto (arquivo ausente): %s", target)
        if changed:
            self._save_manifest_unlocked(valid)
        return valid

    @staticmethod
    def _is_bot_temp_file(item: Path) -> bool:
        """Verify temp file matches bot naming AND has PNG magic bytes or zero-byte aborted write."""
        try:
            size = item.stat().st_size
            if size == 0:
                return True
            with item.open("rb") as fh:
                header = fh.read(len(PNG_MAGIC))
            return header == PNG_MAGIC
        except OSError:
            return False

    def _load_owned_temps_unlocked(self) -> set[str]:
        reg_path = self._paths.metadata_dir / OWNED_TEMPS_FILENAME
        if not reg_path.exists():
            return set()
        try:
            data = json.loads(reg_path.read_text(encoding="utf-8"))
            if isinstance(data, list):
                return {str(x) for x in data if isinstance(x, str)}
        except (OSError, json.JSONDecodeError):
            return set()
        return set()

    def _save_owned_temps_unlocked(self, names: set[str]) -> None:
        reg_path = self._paths.metadata_dir / OWNED_TEMPS_FILENAME
        with contextlib.suppress(OSError):
            reg_path.write_text(json.dumps(sorted(names), indent=2), encoding="utf-8")

    def clean_stale_temp_files(self, min_age_sec: float = DEFAULT_TEMP_MIN_AGE_SEC) -> int:
        """Remove abandoned bot-owned temporary files in temp/ respecting registry, age, and lock."""
        if not self._paths.temp_dir.exists() or has_reparse_ancestor(self._paths.temp_dir):
            return 0

        removed = 0
        now = time.time()
        with self._storage_lock():
            owned_names = self._load_owned_temps_unlocked()
            remaining_owned = set(owned_names)
            for item in self._paths.temp_dir.iterdir():
                if (
                    not item.is_file()
                    or not item.name.startswith(TEMP_PREFIX)
                    or not item.name.endswith(".tmp")
                ):
                    continue
                if item.name not in owned_names:
                    continue
                if is_reparse_or_symlink(item):
                    continue
                resolved = item.resolve(strict=False)
                if resolved in self._active_temp_files:
                    continue
                try:
                    age = now - item.stat().st_mtime
                except OSError:
                    continue
                if age < min_age_sec:
                    continue
                if not self._is_bot_temp_file(item):
                    continue
                with contextlib.suppress(OSError):
                    item.unlink()
                    remaining_owned.discard(item.name)
                    removed += 1
            if remaining_owned != owned_names:
                self._save_owned_temps_unlocked(remaining_owned)
        return removed

    def list_captures(self) -> list[ManagedCaptureEntry]:
        """Return all valid managed captures sorted newest-first."""
        with self._storage_lock():
            entries = self._reconcile_unlocked(self._load_manifest_unlocked())
            entries.sort(key=lambda e: e.created_at, reverse=True)
            return entries

    def save_capture(
        self, capture: CaptureResult
    ) -> tuple[ManagedCaptureEntry, CleanupResult | None]:
        """Atomically save a capture to captures/, register ownership, and apply FIFO retention."""
        if not capture.is_success:
            raise CaptureError("Não há captura válida para salvar.")

        if has_reparse_ancestor(self._paths.data_root):
            raise StoragePathUnsafeError("Diretório de dados contém link simbólico ou junction.")

        self._paths.captures_dir.mkdir(parents=True, exist_ok=True)
        self._paths.temp_dir.mkdir(parents=True, exist_ok=True)

        with self._storage_lock():
            entries = self._reconcile_unlocked(self._load_manifest_unlocked())

            free_bytes = self._get_free_disk_bytes()
            min_free_bytes = self._settings.min_free_disk_mb * 1024 * 1024
            if free_bytes < min_free_bytes:
                raise StorageCapacityError(
                    f"Espaço livre insuficiente ({free_bytes // (1024 * 1024)} MB < reserva mínima de {self._settings.min_free_disk_mb} MB)."
                )

            stamp = capture.timestamp.strftime("%Y%m%d_%H%M%S")
            counter = 1
            while True:
                filename = f"capture_{stamp}_{counter:03d}.png"
                target_path = self._paths.captures_dir / filename
                if not target_path.exists():
                    break
                counter += 1

            self._validate_managed_target(target_path, self._paths.captures_dir)

            pil_image = capture.to_pil_image()
            temp_path: Path | None = None
            try:
                with tempfile.NamedTemporaryFile(
                    dir=self._paths.temp_dir,
                    prefix=TEMP_PREFIX,
                    suffix=".tmp",
                    delete=False,
                ) as tmp_file:
                    temp_path = Path(tmp_file.name)
                self._active_temp_files.add(temp_path.resolve(strict=False))
                owned = self._load_owned_temps_unlocked()
                owned.add(temp_path.name)
                self._save_owned_temps_unlocked(owned)
                pil_image.save(temp_path, format="PNG")
                size_bytes = temp_path.stat().st_size

                max_bytes = self._settings.max_storage_mb * 1024 * 1024
                if self._settings.retention_enabled and size_bytes > max_bytes:
                    raise StorageCapacityError(
                        f"Captura ({size_bytes / (1024 * 1024):.2f} MB) excede o limite total configurado ({self._settings.max_storage_mb} MB)."
                    )

                if free_bytes - size_bytes < min_free_bytes:
                    raise StorageCapacityError(
                        "Espaço livre após salvamento ficaria abaixo da reserva mínima configurada."
                    )

                sha256 = _sha256_file(temp_path)
                os.replace(temp_path, target_path)
                owned_after = self._load_owned_temps_unlocked()
                owned_after.discard(temp_path.name)
                self._save_owned_temps_unlocked(owned_after)
                self._active_temp_files.discard(temp_path.resolve(strict=False))
                temp_path = None
            finally:
                if temp_path is not None:
                    self._active_temp_files.discard(temp_path.resolve(strict=False))
                    if temp_path.exists():
                        with contextlib.suppress(OSError):
                            temp_path.unlink(missing_ok=True)
                    owned_fin = self._load_owned_temps_unlocked()
                    if temp_path.name in owned_fin:
                        owned_fin.discard(temp_path.name)
                        self._save_owned_temps_unlocked(owned_fin)

            entry = ManagedCaptureEntry(
                capture_id=uuid.uuid4().hex[:12],
                filename=filename,
                rel_path=f"captures/{filename}",
                created_at=capture.timestamp.isoformat(timespec="milliseconds"),
                size_bytes=size_bytes,
                sha256=sha256,
                protected=False,
                width=capture.width,
                height=capture.height,
                window_title=(capture.window_identity.title or "")
                if capture.window_identity
                else "",
                process_name=(capture.window_identity.process_name or "")
                if capture.window_identity
                else "",
                session_id=capture.window_identity.session_id if capture.window_identity else None,
                context="general",
                capture_backend=getattr(capture, "capture_backend", "MSS"),
            )
            entries.append(entry)
            self._save_manifest_unlocked(entries)
            logger.info("Captura gerenciada salva: %s (%d bytes)", target_path, size_bytes)

            cleanup_result: CleanupResult | None = None
            if self._settings.retention_enabled and self._settings.cleanup_after_save:
                cleanup_result = self._apply_retention_unlocked(
                    entries, exclude_id=entry.capture_id
                )

            return (entry, cleanup_result)

    @staticmethod
    def _resolve_non_colliding_dest(dest_dir: Path, filename: str) -> tuple[str, Path]:
        candidate = dest_dir / filename
        if not candidate.exists() and not is_reparse_or_symlink(candidate):
            return (filename, candidate)
        stem = Path(filename).stem
        suffix = Path(filename).suffix
        counter = 1
        while True:
            alt_name = f"{stem}_alt_{counter:02d}{suffix}"
            alt_path = dest_dir / alt_name
            if not alt_path.exists() and not is_reparse_or_symlink(alt_path):
                return (alt_name, alt_path)
            counter += 1

    @staticmethod
    def _atomic_move_no_overwrite(src: Path, dst: Path) -> None:
        """Move src to dst without overwriting an existing destination."""
        try:
            os.link(src, dst)
            src.unlink()
            return
        except FileExistsError:
            raise
        except OSError:
            if sys.platform == "win32":
                import ctypes

                if ctypes.windll.kernel32.MoveFileW(str(src), str(dst)):
                    return
                err = ctypes.GetLastError()
                if err in (80, 183):  # ERROR_FILE_EXISTS / ERROR_ALREADY_EXISTS
                    raise FileExistsError(f"Destino já existe: {dst}") from None
                raise ctypes.WinError(err) from None
            if dst.exists():
                raise FileExistsError(f"Destino já existe: {dst}") from None
            os.replace(src, dst)

    @classmethod
    def _move_without_overwrite(cls, src: Path, dst_dir: Path, filename: str) -> tuple[str, Path]:
        """Move src into dst_dir so existing files are never overwritten."""
        for attempt in range(50):
            if attempt == 0:
                cand_name = filename
            else:
                stem = Path(filename).stem
                suffix = Path(filename).suffix
                cand_name = f"{stem}_alt_{attempt:02d}{suffix}"
            dst = dst_dir / cand_name
            if dst.exists() or is_reparse_or_symlink(dst):
                continue
            try:
                cls._atomic_move_no_overwrite(src, dst)
                return (cand_name, dst)
            except FileExistsError:
                continue
        raise StorageError(f"Não foi possível encontrar nome livre em {dst_dir} para '{filename}'.")

    def _move_capture_with_rollback(
        self,
        entries: list[ManagedCaptureEntry],
        entry: ManagedCaptureEntry,
        src_dir: Path,
        dst_dir: Path,
        target_protected: bool,
    ) -> ManagedCaptureEntry:
        src = src_dir / entry.filename
        ok, reason = self._verify_entry_content_identity(entry, src, src_dir)
        if not ok:
            raise StorageError(
                f"Operação recusada para '{entry.filename}': {reason} Arquivo preservado."
            )

        dst_filename, dst = self._move_without_overwrite(src, dst_dir, entry.filename)

        old_filename = entry.filename
        old_rel = entry.rel_path
        old_protected = entry.protected

        try:
            entry.filename = dst_filename
            entry.protected = target_protected
            entry.rel_path = (
                f"protected/{dst_filename}" if target_protected else f"captures/{dst_filename}"
            )
            self._save_manifest_unlocked(entries)
        except Exception as exc:
            entry.filename = old_filename
            entry.rel_path = old_rel
            entry.protected = old_protected
            rollback_error: Exception | None = None
            if dst.exists() and not src.exists():
                try:
                    self._atomic_move_no_overwrite(dst, src)
                except Exception as rb_exc:
                    rollback_error = rb_exc
            if rollback_error is not None:
                logger.critical(
                    "Falha ao salvar manifesto (%s) E falha no rollback de '%s' -> '%s' (%s). Arquivo preservado em '%s'.",
                    exc,
                    dst,
                    src,
                    rollback_error,
                    dst,
                )
                raise StorageError(
                    f"Falha ao atualizar manifesto ({exc}) e falha ao reverter movimentação ({rollback_error}). "
                    f"Arquivo preservado em '{dst}'."
                ) from exc
            raise StorageError(
                f"Falha ao atualizar manifesto após movimentação; operação revertida: {exc}"
            ) from exc

        return entry

    def protect_capture(self, capture_id: str) -> ManagedCaptureEntry:
        """Move a managed capture into protected/ without overwriting collisions."""
        with self._storage_lock():
            self._paths.protected_dir.mkdir(parents=True, exist_ok=True)
            entries = self._reconcile_unlocked(self._load_manifest_unlocked())
            for entry in entries:
                if entry.capture_id != capture_id:
                    continue
                if entry.protected:
                    return entry
                updated = self._move_capture_with_rollback(
                    entries,
                    entry,
                    src_dir=self._paths.captures_dir,
                    dst_dir=self._paths.protected_dir,
                    target_protected=True,
                )
                logger.info("Captura protegida: %s", self._paths.protected_dir / updated.filename)
                return updated
        raise StorageError(f"Captura não encontrada para proteção: {capture_id}")

    def unprotect_capture(self, capture_id: str) -> ManagedCaptureEntry:
        """Move a capture back to captures/ without overwriting collisions."""
        with self._storage_lock():
            self._paths.captures_dir.mkdir(parents=True, exist_ok=True)
            entries = self._reconcile_unlocked(self._load_manifest_unlocked())
            for entry in entries:
                if entry.capture_id != capture_id:
                    continue
                if not entry.protected:
                    return entry
                updated = self._move_capture_with_rollback(
                    entries,
                    entry,
                    src_dir=self._paths.protected_dir,
                    dst_dir=self._paths.captures_dir,
                    target_protected=False,
                )
                logger.info(
                    "Proteção removida da captura: %s", self._paths.captures_dir / updated.filename
                )
                return updated
        raise StorageError(f"Captura não encontrada: {capture_id}")

    def apply_retention(self) -> CleanupResult:
        """Apply FIFO retention policy over temporary managed captures."""
        with self._storage_lock():
            entries = self._reconcile_unlocked(self._load_manifest_unlocked())
            if not self._settings.retention_enabled:
                return CleanupResult(0, 0, 0, "Retenção automática desativada.", True)
            return self._apply_retention_unlocked(entries)

    def _apply_retention_unlocked(
        self,
        entries: list[ManagedCaptureEntry],
        exclude_id: str | None = None,
    ) -> CleanupResult:
        temp_entries = sorted(
            [e for e in entries if not e.protected],
            key=lambda e: e.created_at,
        )
        max_count = max(1, self._settings.max_saved_captures)
        max_bytes = max(1, self._settings.max_storage_mb) * 1024 * 1024

        total_bytes = sum(e.size_bytes for e in temp_entries)
        total_count = len(temp_entries)

        to_remove: list[ManagedCaptureEntry] = []
        for entry in temp_entries:
            if total_count <= max_count and total_bytes <= max_bytes:
                break
            if exclude_id and entry.capture_id == exclude_id:
                continue
            to_remove.append(entry)
            total_count -= 1
            total_bytes -= entry.size_bytes

        result = self._delete_entries_unlocked(entries, to_remove, reason="Política FIFO")
        remaining_temp = [e for e in self._load_manifest_unlocked() if not e.protected]
        rem_count = len(remaining_temp)
        rem_bytes = sum(e.size_bytes for e in remaining_temp)
        limits_ok = rem_count <= max_count and rem_bytes <= max_bytes
        if not limits_ok:
            summary = (
                f"{result.summary} ATENÇÃO: limites não restabelecidos "
                f"({rem_count}/{max_count} arq., {rem_bytes / (1024 * 1024):.2f}/{self._settings.max_storage_mb} MB)."
            )
            self._last_cleanup_summary = summary
            return CleanupResult(
                result.removed_count,
                result.freed_bytes,
                result.failed_count,
                summary,
                limits_satisfied=False,
            )
        return result

    def plan_clear_temporary(self) -> CleanupPlan:
        """Build a safe deletion plan for all eligible temporary managed captures."""
        with self._storage_lock():
            entries = self._reconcile_unlocked(self._load_manifest_unlocked())
            eligible = [e for e in entries if not e.protected]
            return CleanupPlan(
                eligible_ids=tuple(e.capture_id for e in eligible),
                file_count=len(eligible),
                bytes_to_free=sum(e.size_bytes for e in eligible),
                target_directory=self._paths.captures_dir,
            )

    def clear_temporary_captures(self, confirmed_plan: CleanupPlan) -> CleanupResult:
        """Execute a confirmed cleanup plan after revalidating every file."""
        with self._storage_lock():
            entries = self._reconcile_unlocked(self._load_manifest_unlocked())
            id_set = set(confirmed_plan.eligible_ids)
            to_remove = [e for e in entries if not e.protected and e.capture_id in id_set]
            return self._delete_entries_unlocked(entries, to_remove, reason="Limpeza manual")

    def _delete_entries_unlocked(
        self,
        entries: list[ManagedCaptureEntry],
        to_remove: list[ManagedCaptureEntry],
        reason: str,
    ) -> CleanupResult:
        if not to_remove:
            summary = f"{reason}: nenhuma captura elegível para remoção."
            self._last_cleanup_at = datetime.now().strftime("%H:%M:%S")
            self._last_cleanup_summary = summary
            return CleanupResult(0, 0, 0, summary, limits_satisfied=True)

        removed_ids: set[str] = set()
        freed = 0
        failed = 0
        for entry in to_remove:
            if entry.protected:
                continue
            target = self._paths.captures_dir / entry.filename
            try:
                ok, mismatch_reason = self._verify_entry_content_identity(
                    entry, target, self._paths.captures_dir
                )
                if not ok:
                    failed += 1
                    logger.warning(
                        "Inconsistência de identidade em %s (%s); arquivo preservado.",
                        target,
                        mismatch_reason,
                    )
                    continue
                target.unlink()
                removed_ids.add(entry.capture_id)
                freed += entry.size_bytes
            except (OSError, StoragePathUnsafeError) as exc:
                failed += 1
                logger.warning("Falha ao excluir captura %s: %s", target, exc)

        if removed_ids:
            remaining = [e for e in entries if e.capture_id not in removed_ids]
            self._save_manifest_unlocked(remaining)

        summary = (
            f"{reason}: {len(removed_ids)} removida(s) "
            f"({freed / (1024 * 1024):.2f} MB liberados), {failed} falha(s)."
        )
        self._last_cleanup_at = datetime.now().strftime("%H:%M:%S")
        self._last_cleanup_summary = summary
        logger.info(summary)
        return CleanupResult(
            len(removed_ids), freed, failed, summary, limits_satisfied=(failed == 0)
        )

    def _get_free_disk_bytes(self) -> int:
        try:
            target = (
                self._paths.data_root
                if self._paths.data_root.exists()
                else self._paths.bootstrap_dir
            )
            return int(shutil.disk_usage(target).free)
        except OSError:
            return 0

    def get_stats(self) -> StorageStats:
        """Compute real-time storage metrics across managed captures and disk."""
        with self._storage_lock():
            entries = self._reconcile_unlocked(self._load_manifest_unlocked())
            temp_entries = [e for e in entries if not e.protected]
            prot_entries = [e for e in entries if e.protected]
            temp_bytes = sum(e.size_bytes for e in temp_entries)
            prot_bytes = sum(e.size_bytes for e in prot_entries)

            total_dir_bytes = 0
            for sub in (
                self._paths.captures_dir,
                self._paths.protected_dir,
                self._paths.logs_dir,
                self._paths.review_dir,
                self._paths.temp_dir,
                self._paths.metadata_dir,
            ):
                if sub.exists() and not is_reparse_or_symlink(sub):
                    for item in sub.iterdir():
                        if item.is_file() and not is_reparse_or_symlink(item):
                            with contextlib.suppress(OSError):
                                total_dir_bytes += item.stat().st_size

            return StorageStats(
                data_root=self._paths.data_root,
                temporary_count=len(temp_entries),
                protected_count=len(prot_entries),
                temporary_bytes=temp_bytes,
                protected_bytes=prot_bytes,
                total_dir_bytes=total_dir_bytes,
                free_disk_bytes=self._get_free_disk_bytes(),
                max_saved_captures=self._settings.max_saved_captures,
                max_storage_mb=self._settings.max_storage_mb,
                min_free_disk_mb=self._settings.min_free_disk_mb,
                retention_enabled=self._settings.retention_enabled,
                last_cleanup_at=self._last_cleanup_at,
                last_cleanup_summary=self._last_cleanup_summary,
            )
