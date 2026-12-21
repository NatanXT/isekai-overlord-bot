"""Bounded, integrity-checked LRU cache for recognition templates."""

from __future__ import annotations

import hashlib
import threading
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from isekai_bot.core.exceptions import StorageError
from isekai_bot.core.paths import is_reparse_or_symlink
from isekai_bot.vision.calibration.models import ElementReference


@dataclass(frozen=True, slots=True)
class CachedTemplate:
    """Validated BGR + grayscale template arrays."""

    template_id: str
    sha256: str
    bgr: np.ndarray
    gray: np.ndarray
    byte_size: int


class TemplateCache:
    """Thread-safe bounded LRU cache that validates SHA-256 and PNG integrity on load."""

    def __init__(self, max_entries: int = 64, max_bytes: int = 16 * 1024 * 1024) -> None:
        self._max_entries = max(4, max_entries)
        self._max_bytes = max(1024 * 1024, max_bytes)
        self._lock = threading.Lock()
        self._entries: OrderedDict[tuple[str, str], CachedTemplate] = OrderedDict()
        self._current_bytes = 0

    @property
    def entry_count(self) -> int:
        with self._lock:
            return len(self._entries)

    @property
    def current_bytes(self) -> int:
        with self._lock:
            return self._current_bytes

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()
            self._current_bytes = 0

    def invalidate_template(self, template_id: str) -> None:
        """Remove all cached entries belonging to a modified, disabled, or deleted template."""
        with self._lock:
            keys = [k for k in self._entries if k[0] == template_id]
            for k in keys:
                evicted = self._entries.pop(k)
                self._current_bytes = max(0, self._current_bytes - evicted.byte_size)

    def get_or_load(self, templates_dir: Path, ref: ElementReference) -> CachedTemplate:
        """Load and verify a template PNG from disk or return the cached entry."""
        if not ref.template_id or not ref.template_rel_path:
            raise StorageError(f"Referência '{ref.reference_id}' sem caminho de template.")

        cache_key = (ref.template_id, ref.template_sha256)
        with self._lock:
            cached = self._entries.get(cache_key)
            if cached is not None:
                self._entries.move_to_end(cache_key)
                return cached

        root = templates_dir.resolve()
        candidate = (root / ref.template_rel_path).resolve()
        if not candidate.is_relative_to(root):
            raise StorageError(f"Caminho de template fora da raiz: {ref.template_rel_path}")
        if not candidate.exists() or not candidate.is_file() or is_reparse_or_symlink(candidate):
            raise StorageError(f"Arquivo de template ausente ou inválido: {ref.template_rel_path}")

        raw_bytes = candidate.read_bytes()
        actual_sha = hashlib.sha256(raw_bytes).hexdigest()
        if ref.template_sha256 and actual_sha != ref.template_sha256:
            raise StorageError(
                f"SHA-256 divergente para template '{ref.template_id}' ({actual_sha[:12]} != {ref.template_sha256[:12]})."
            )

        arr = np.frombuffer(raw_bytes, dtype=np.uint8)
        bgr = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        if bgr is None or bgr.size == 0 or bgr.shape[0] <= 0 or bgr.shape[1] <= 0:
            raise StorageError(f"PNG de template corrompido: {ref.template_rel_path}")

        gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
        byte_size = int(bgr.nbytes + gray.nbytes)
        entry = CachedTemplate(
            template_id=ref.template_id,
            sha256=actual_sha,
            bgr=bgr,
            gray=gray,
            byte_size=byte_size,
        )

        if byte_size > self._max_bytes:
            return entry

        with self._lock:
            self._entries[cache_key] = entry
            self._entries.move_to_end(cache_key)
            self._current_bytes += byte_size
            while self._entries and (
                len(self._entries) > self._max_entries or self._current_bytes > self._max_bytes
            ):
                _, evicted = self._entries.popitem(last=False)
                self._current_bytes = max(0, self._current_bytes - evicted.byte_size)

        return entry
