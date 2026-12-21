"""Atomic JSON persistence and v1->v2 migration for CalibrationProfile entities."""

from __future__ import annotations

import contextlib
import json
import logging
import os
import re
import tempfile
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

from isekai_bot.core.exceptions import StorageError, StoragePathUnsafeError
from isekai_bot.core.paths import has_reparse_ancestor, is_reparse_or_symlink
from isekai_bot.vision.calibration.models import (
    CALIBRATION_PROFILE_SCHEMA_VERSION,
    CalibrationProfile,
    CatalogElement,
    ElementReference,
    ElementStatus,
    RegionOfInterest,
    SamplePolarity,
)

logger = logging.getLogger(__name__)

_SAFE_ID_RE = re.compile(r"^[A-Za-z0-9._-]+$")


def validate_safe_id(identifier: str, kind: str = "identificador") -> str:
    cleaned = identifier.strip()
    if not cleaned or ".." in cleaned or not _SAFE_ID_RE.match(cleaned):
        raise StoragePathUnsafeError(f"{kind} inválido: {identifier!r}")
    return cleaned


class ProfileRepository:
    """Loads, migrates, saves, and deletes calibration profiles safely."""

    def __init__(self, profiles_dir: Path) -> None:
        self._profiles_dir = profiles_dir

    @property
    def profiles_dir(self) -> Path:
        return self._profiles_dir

    def _profile_path(self, profile_id: str) -> Path:
        safe_id = validate_safe_id(profile_id, "profile_id")
        if has_reparse_ancestor(self._profiles_dir):
            raise StoragePathUnsafeError("Diretório de perfis contém link ou junction.")
        target = (self._profiles_dir / f"{safe_id}.json").resolve(strict=False)
        if target.parent != self._profiles_dir.resolve(strict=False):
            raise StoragePathUnsafeError("Caminho de perfil fora do diretório autorizado.")
        if is_reparse_or_symlink(target):
            raise StoragePathUnsafeError("Arquivo de perfil não pode ser symlink ou junction.")
        return target

    def save(self, profile: CalibrationProfile) -> Path:
        self._profiles_dir.mkdir(parents=True, exist_ok=True)
        target = self._profile_path(profile.profile_id)
        now_iso = datetime.now().isoformat(timespec="seconds")
        if not profile.created_at:
            profile.created_at = now_iso
        profile.updated_at = now_iso
        profile.schema_version = CALIBRATION_PROFILE_SCHEMA_VERSION

        payload = asdict(profile)
        serialized = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
        tmp_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=self._profiles_dir,
                prefix=".profile_",
                suffix=".tmp",
                delete=False,
            ) as tmp:
                tmp_path = Path(tmp.name)
                tmp.write(serialized)
                tmp.flush()
                os.fsync(tmp.fileno())
            os.replace(tmp_path, target)
            return target
        except OSError as exc:
            if tmp_path is not None:
                tmp_path.unlink(missing_ok=True)
            raise StorageError(f"Falha ao salvar perfil '{profile.name}': {exc}") from exc

    def _backup_v1_file(self, target: Path, raw_text: str) -> None:
        backup_dir = self._profiles_dir / "backups"
        backup_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        backup_path = backup_dir / f"{target.stem}.v1.{stamp}.bak.json"
        if not backup_path.exists():
            backup_path.write_text(raw_text, encoding="utf-8")

    def load(self, profile_id: str) -> CalibrationProfile:
        target = self._profile_path(profile_id)
        if not target.exists():
            raise StorageError(f"Perfil não encontrado: {profile_id}")
        try:
            raw_text = target.read_text(encoding="utf-8")
            raw = json.loads(raw_text)
        except (OSError, json.JSONDecodeError) as exc:
            raise StorageError(f"Perfil corrompido ou ilegível ({profile_id}): {exc}") from exc

        was_v1 = isinstance(raw, dict) and raw.get("schema_version") == 1
        profile = self.deserialize_profile(raw)
        if was_v1:
            self._backup_v1_file(target, raw_text)
            self.save(profile)
            logger.info("Perfil '%s' migrado de schema v1 para v2 (backup criado).", profile.name)
        return profile

    @staticmethod
    def deserialize_profile(raw: object) -> CalibrationProfile:
        if not isinstance(raw, dict):
            raise StorageError("Formato de perfil inválido (esperado objeto JSON).")
        schema_ver = raw.get("schema_version")
        if schema_ver not in (1, CALIBRATION_PROFILE_SCHEMA_VERSION):
            raise StorageError(f"Versão de schema de perfil incompatível: {schema_ver!r}")

        profile_id = validate_safe_id(str(raw["profile_id"]), "profile_id")
        name = str(raw["name"]).strip()
        if not name:
            raise StorageError("Nome do perfil não pode ser vazio.")

        elements_raw = raw.get("elements") or {}
        if not isinstance(elements_raw, dict):
            raise StorageError("Campo 'elements' inválido no perfil.")

        elements: dict[str, RegionOfInterest] = {}
        for elem_id, roi_raw in elements_raw.items():
            if not isinstance(roi_raw, dict):
                continue
            elements[str(elem_id)] = RegionOfInterest(
                roi_id=str(roi_raw["roi_id"]),
                element_id=str(roi_raw["element_id"]),
                profile_id=str(roi_raw["profile_id"]),
                x=int(roi_raw["x"]),
                y=int(roi_raw["y"]),
                width=int(roi_raw["width"]),
                height=int(roi_raw["height"]),
                normalized_x=float(roi_raw["normalized_x"]),
                normalized_y=float(roi_raw["normalized_y"]),
                normalized_width=float(roi_raw["normalized_width"]),
                normalized_height=float(roi_raw["normalized_height"]),
                reference_width=int(roi_raw["reference_width"]),
                reference_height=int(roi_raw["reference_height"]),
                source_capture_id=roi_raw.get("source_capture_id"),
                created_at=str(roi_raw.get("created_at", "")),
                updated_at=str(roi_raw.get("updated_at", "")),
            )

        references: dict[str, ElementReference] = {}
        refs_raw = raw.get("references") or {}
        if isinstance(refs_raw, dict):
            for ref_id, rr in refs_raw.items():
                if not isinstance(rr, dict):
                    continue
                references[str(ref_id)] = ElementReference(
                    reference_id=str(rr["reference_id"]),
                    profile_id=str(rr["profile_id"]),
                    element_id=str(rr["element_id"]),
                    friendly_name=str(rr.get("friendly_name", rr["element_id"])),
                    template_id=str(rr["template_id"]),
                    roi_id=str(rr["roi_id"]),
                    x=int(rr["x"]),
                    y=int(rr["y"]),
                    width=int(rr["width"]),
                    height=int(rr["height"]),
                    normalized_x=float(rr["normalized_x"]),
                    normalized_y=float(rr["normalized_y"]),
                    normalized_width=float(rr["normalized_width"]),
                    normalized_height=float(rr["normalized_height"]),
                    reference_width=int(rr["reference_width"]),
                    reference_height=int(rr["reference_height"]),
                    source_image_id=str(rr.get("source_image_id", "")),
                    source_kind=str(rr.get("source_kind", "legacy")),
                    source_label=str(rr.get("source_label", "")),
                    template_rel_path=str(rr.get("template_rel_path", "")),
                    template_sha256=str(rr.get("template_sha256", "")),
                    polarity=SamplePolarity(str(rr.get("polarity", SamplePolarity.POSITIVE.value))),
                    enabled=bool(rr.get("enabled", True)),
                    notes=str(rr.get("notes", "")),
                    dpi=rr.get("dpi"),
                    display_scale=rr.get("display_scale"),
                    needs_review=bool(rr.get("needs_review", False)),
                    schema_version=int(
                        rr.get("schema_version", CALIBRATION_PROFILE_SCHEMA_VERSION)
                    ),
                    created_at=str(rr.get("created_at", "")),
                    updated_at=str(rr.get("updated_at", "")),
                )

        custom_raw = raw.get("custom_elements") or []
        custom_elements: list[CatalogElement] = []
        if isinstance(custom_raw, list):
            for ce in custom_raw:
                if not isinstance(ce, dict):
                    continue
                custom_elements.append(
                    CatalogElement(
                        element_id=str(ce["element_id"]),
                        context=str(ce.get("context", "Personalizado")),
                        display_name_pt=str(ce.get("display_name_pt", ce["element_id"])),
                        description_pt=str(ce.get("description_pt", "")),
                        status=ElementStatus(str(ce.get("status", ElementStatus.OBSERVED.value))),
                        is_custom=True,
                        supports_polarity=bool(ce.get("supports_polarity", True)),
                    )
                )

        return CalibrationProfile(
            profile_id=profile_id,
            name=name,
            description=str(raw.get("description", "")),
            schema_version=CALIBRATION_PROFILE_SCHEMA_VERSION,
            game_process_name=str(raw.get("game_process_name", "IsekaiWaifuOverlord.exe")),
            game_window_title=str(raw.get("game_window_title", "IsekaiWaifuOverlord")),
            client_width=int(raw.get("client_width", 0)),
            client_height=int(raw.get("client_height", 0)),
            aspect_ratio=str(raw.get("aspect_ratio", "0:0")),
            dpi=raw.get("dpi"),
            display_scale=raw.get("display_scale"),
            language=str(raw.get("language", "pt-BR")),
            created_at=str(raw.get("created_at", "")),
            updated_at=str(raw.get("updated_at", "")),
            calibration_status=ElementStatus(
                str(raw.get("calibration_status", ElementStatus.PENDING.value))
            ),
            archived=bool(raw.get("archived", False)),
            elements=elements,
            references=references,
            custom_elements=custom_elements,
        )

    def list_profiles(self, include_archived: bool = False) -> list[CalibrationProfile]:
        if not self._profiles_dir.exists() or has_reparse_ancestor(self._profiles_dir):
            return []
        profiles: list[CalibrationProfile] = []
        for item in sorted(self._profiles_dir.glob("*.json")):
            if is_reparse_or_symlink(item):
                continue
            try:
                prof = self.load(item.stem)
                if include_archived or not prof.archived:
                    profiles.append(prof)
            except Exception as exc:
                logger.warning("Ignorando perfil inválido %s: %s", item.name, exc)
        profiles.sort(key=lambda p: p.updated_at or p.created_at, reverse=True)
        return profiles

    def delete(self, profile_id: str) -> None:
        target = self._profile_path(profile_id)
        if target.exists():
            with contextlib.suppress(OSError):
                target.unlink()
