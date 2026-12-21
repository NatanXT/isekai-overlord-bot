"""Lossless PNG template persistence isolated from temporary FIFO retention."""

from __future__ import annotations

import contextlib
import hashlib
import json
import logging
import os
import re
import tempfile
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from isekai_bot.core.exceptions import StorageError, StoragePathUnsafeError
from isekai_bot.core.paths import has_reparse_ancestor, is_reparse_or_symlink
from isekai_bot.vision.calibration.models import (
    TEMPLATES_MANIFEST_SCHEMA_VERSION,
    ElementStatus,
    SamplePolarity,
    VisualTemplate,
)
from isekai_bot.vision.calibration.profile_repository import validate_safe_id

logger = logging.getLogger(__name__)

TEMPLATES_MANIFEST_FILENAME = "templates_manifest.json"
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


class TemplateRepository:
    """Manages lossless PNG visual templates under calibration/templates/."""

    def __init__(self, templates_dir: Path) -> None:
        self._templates_dir = templates_dir

    @property
    def templates_dir(self) -> Path:
        return self._templates_dir

    @property
    def manifest_path(self) -> Path:
        return self._templates_dir / TEMPLATES_MANIFEST_FILENAME

    def _load_manifest(self) -> list[VisualTemplate]:
        if not self.manifest_path.exists():
            return []
        try:
            raw = json.loads(self.manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            logger.error("Manifesto de templates corrompido: %s", exc)
            return []

        if (
            not isinstance(raw, dict)
            or raw.get("schema_version") != TEMPLATES_MANIFEST_SCHEMA_VERSION
        ):
            return []

        items = raw.get("templates")
        if not isinstance(items, list):
            return []

        result: list[VisualTemplate] = []
        seen_ids: set[str] = set()
        for item in items:
            if not isinstance(item, dict):
                continue
            try:
                tid = validate_safe_id(str(item["template_id"]), "template_id")
                pid = validate_safe_id(str(item["profile_id"]), "profile_id")
                eid = validate_safe_id(str(item["element_id"]), "element_id")
                filename = str(item["filename"]).strip()
                if Path(filename).name != filename or not filename.lower().endswith(".png"):
                    continue
                sha256 = str(item["sha256"]).strip().lower()
                if tid in seen_ids or not _SHA256_RE.match(sha256):
                    continue
                seen_ids.add(tid)
                result.append(
                    VisualTemplate(
                        template_id=tid,
                        element_id=eid,
                        profile_id=pid,
                        roi_id=str(item["roi_id"]),
                        filename=filename,
                        rel_path=f"{pid}/{eid}/{filename}",
                        width=int(item["width"]),
                        height=int(item["height"]),
                        sha256=sha256,
                        created_at=str(item["created_at"]),
                        source_capture_id=item.get("source_capture_id"),
                        notes=str(item.get("notes", "")),
                        status=ElementStatus(
                            str(item.get("status", ElementStatus.CALIBRATED.value))
                        ),
                        polarity=SamplePolarity(
                            str(item.get("polarity", SamplePolarity.POSITIVE.value))
                        ),
                        enabled=bool(item.get("enabled", True)),
                    )
                )
            except (KeyError, TypeError, ValueError, StoragePathUnsafeError):
                continue
        return result

    def _save_manifest(self, templates: list[VisualTemplate]) -> None:
        self._templates_dir.mkdir(parents=True, exist_ok=True)
        payload = {
            "schema_version": TEMPLATES_MANIFEST_SCHEMA_VERSION,
            "updated_at": datetime.now().isoformat(timespec="seconds"),
            "templates": [asdict(t) for t in templates],
        }
        serialized = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
        tmp_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=self._templates_dir,
                prefix=".tmanifest_",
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
            raise StorageError(f"Falha ao salvar manifesto de templates: {exc}") from exc

    def resolve_template_path(self, template: VisualTemplate) -> Path:
        pid = validate_safe_id(template.profile_id, "profile_id")
        eid = validate_safe_id(template.element_id, "element_id")
        if Path(template.filename).name != template.filename:
            raise StoragePathUnsafeError("Nome de arquivo de template inválido.")
        target = (self._templates_dir / pid / eid / template.filename).resolve(strict=False)
        expected_parent = (self._templates_dir / pid / eid).resolve(strict=False)
        if target.parent != expected_parent:
            raise StoragePathUnsafeError("Caminho de template fora do diretório autorizado.")
        if has_reparse_ancestor(expected_parent) or is_reparse_or_symlink(target):
            raise StoragePathUnsafeError("Caminho de template contém link ou junction.")
        return target

    def save_crop_png(
        self,
        crop_bgr: np.ndarray,
        template: VisualTemplate,
        overwrite: bool = False,
    ) -> VisualTemplate:
        """Persist lossless PNG crop and register SHA-256 in templates manifest."""
        pid = validate_safe_id(template.profile_id, "profile_id")
        eid = validate_safe_id(template.element_id, "element_id")
        dest_dir = self._templates_dir / pid / eid
        dest_dir.mkdir(parents=True, exist_ok=True)
        target = self.resolve_template_path(template)

        if target.exists() and not overwrite:
            raise StorageError(f"Template já existe em {target.name}; use substituição explícita.")

        rgb = cv2.cvtColor(crop_bgr, cv2.COLOR_BGR2RGB)
        pil_img = Image.fromarray(rgb, mode="RGB")

        tmp_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                dir=dest_dir,
                prefix=".tpl_",
                suffix=".tmp",
                delete=False,
            ) as tmp:
                tmp_path = Path(tmp.name)
            pil_img.save(tmp_path, format="PNG")
            sha256 = _sha256_file(tmp_path)
            if overwrite:
                os.replace(tmp_path, target)
            else:
                try:
                    os.link(tmp_path, target)
                    tmp_path.unlink()
                except OSError:
                    if target.exists():
                        raise StorageError("Colisão detectada ao salvar template.") from None
                    os.replace(tmp_path, target)
            tmp_path = None
        finally:
            if tmp_path is not None and tmp_path.exists():
                with contextlib.suppress(OSError):
                    tmp_path.unlink(missing_ok=True)

        template.sha256 = sha256
        template.width = int(crop_bgr.shape[1])
        template.height = int(crop_bgr.shape[0])
        template.rel_path = f"{pid}/{eid}/{template.filename}"

        templates = [t for t in self._load_manifest() if t.template_id != template.template_id]
        templates.append(template)
        self._save_manifest(templates)
        return template

    def list_templates(
        self,
        profile_id: str | None = None,
        element_id: str | None = None,
    ) -> list[VisualTemplate]:
        templates = self._load_manifest()
        filtered: list[VisualTemplate] = []
        for t in templates:
            if profile_id and t.profile_id != profile_id:
                continue
            if element_id and t.element_id != element_id:
                continue
            filtered.append(t)
        filtered.sort(key=lambda t: t.created_at, reverse=True)
        return filtered

    def update_template(self, updated: VisualTemplate) -> VisualTemplate:
        templates = self._load_manifest()
        replaced = False
        for idx, existing in enumerate(templates):
            if existing.template_id == updated.template_id:
                templates[idx] = updated
                replaced = True
                break
        if not replaced:
            raise StorageError(f"Template não encontrado: {updated.template_id}")
        self._save_manifest(templates)
        return updated

    def delete_template(self, template_id: str) -> None:
        templates = self._load_manifest()
        target_entry = next((t for t in templates if t.template_id == template_id), None)
        if target_entry is None:
            raise StorageError(f"Template não encontrado: {template_id}")

        target_path = self.resolve_template_path(target_entry)
        if target_path.exists():
            if _sha256_file(target_path) != target_entry.sha256:
                raise StorageError(
                    "SHA-256 do template diverge do manifesto; exclusão recusada para preservar integridade."
                )
            target_path.unlink()

        remaining = [t for t in templates if t.template_id != template_id]
        self._save_manifest(remaining)

    def get_total_bytes(self) -> int:
        total = 0
        if not self._templates_dir.exists() or has_reparse_ancestor(self._templates_dir):
            return 0
        for root_str, _dirs, files in os.walk(self._templates_dir, followlinks=False):
            root_p = Path(root_str)
            for fname in files:
                fpath = root_p / fname
                if not is_reparse_or_symlink(fpath):
                    with contextlib.suppress(OSError):
                        total += fpath.stat().st_size
        return total
