"""Regression tests for R0.1.0-C.1 residual fixes."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import customtkinter as ctk
import numpy as np
import pytest

from isekai_bot.core.exceptions import StorageError
from isekai_bot.core.paths import AppPaths, ensure_directories, resolve_app_paths
from isekai_bot.review.exporter import collect_allowlisted_files
from isekai_bot.ui.components.toast_manager import ToastManager
from isekai_bot.ui.theme.tokens import DARK_TOKENS
from isekai_bot.vision.calibration.calibration_service import (
    CalibrationService,
    compute_image_source_id,
)
from isekai_bot.vision.calibration.models import SamplePolarity


def _make_paths(root: Path) -> AppPaths:
    paths = resolve_app_paths(bootstrap_dir=root / "bootstrap", data_root=root / "data")
    ensure_directories(paths)
    return paths


def _sample_bgr(seed: int = 1) -> np.ndarray:
    rng = np.random.default_rng(seed)
    return rng.integers(0, 255, size=(240, 320, 3), dtype=np.uint8)


def test_toast_manager_hides_container_when_empty(ctk_root: ctk.CTk) -> None:
    win = ctk.CTkToplevel(ctk_root)
    try:
        tm = ToastManager(win, DARK_TOKENS)
        assert tm.active_count == 0
        assert tm._container.place_info() == {}
        tm.show("Teste", "info")
        assert tm.active_count == 1
        assert tm._container.place_info() != {}
        tm.clear_all()
        assert tm.active_count == 0
        assert tm._container.place_info() == {}
    finally:
        win.destroy()


def test_exporter_includes_src_review_package_but_excludes_root_review(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    (repo / "src" / "isekai_bot" / "review").mkdir(parents=True)
    (repo / "src" / "isekai_bot" / "review" / "exporter.py").write_text("# code", encoding="utf-8")
    (repo / "review").mkdir(parents=True)
    (repo / "review" / "old.zip").write_bytes(b"zip")
    (repo / "pyproject.toml").write_text("[project]\nname='x'\n", encoding="utf-8")

    files = collect_allowlisted_files(repo)
    rels = {f.relative_to(repo).as_posix() for f in files}
    assert "src/isekai_bot/review/exporter.py" in rels
    assert "review/old.zip" not in rels


def test_compute_image_source_id_is_canonical_across_origins() -> None:
    img = _sample_bgr(42)
    id_live = compute_image_source_id(img, capture_id=None)
    id_hist = compute_image_source_id(img.copy(), capture_id="cap_999")
    assert id_live == id_hist
    assert id_live.startswith("img_")


def test_import_v2_profile_remaps_template_ids_with_and_without_collision(tmp_path: Path) -> None:
    src_paths = _make_paths(tmp_path / "src_env")
    src_svc = CalibrationService(src_paths)
    profile = src_svc.create_profile("Perfil V2", "desc", None)
    profile.client_width = 320
    profile.client_height = 240
    src_svc.profiles_repo.save(profile)

    img = _sample_bgr(7)
    ref = src_svc.save_new_reference(
        profile=profile,
        element_id="forge.auto_button",
        image_bgr=img,
        x=10,
        y=20,
        width=60,
        height=30,
        source_image_id=compute_image_source_id(img),
        polarity=SamplePolarity.POSITIVE,
    )
    orig_tpl_id = ref.template_id
    zip_path = tmp_path / "pkg.zip"
    src_svc.export_profile_package(profile.profile_id, zip_path)

    # Clean environment (no collision)
    clean_paths = _make_paths(tmp_path / "clean_env")
    clean_svc = CalibrationService(clean_paths)
    imported_clean = clean_svc.import_profile_package(zip_path)
    imp_ref = next(iter(imported_clean.references.values()))
    assert imp_ref.profile_id == imported_clean.profile_id
    assert imp_ref.template_id != orig_tpl_id
    assert imp_ref.template_rel_path.startswith(f"{imported_clean.profile_id}/forge.auto_button/")
    assert not imp_ref.needs_review
    tpl_file = clean_paths.calibration_templates_dir / imp_ref.template_rel_path
    assert tpl_file.exists()

    # Collision import into same clean_svc
    imported_dup = clean_svc.import_profile_package(zip_path, import_as_new_on_collision=True)
    assert imported_dup.profile_id != imported_clean.profile_id
    dup_ref = next(iter(imported_dup.references.values()))
    assert dup_ref.profile_id == imported_dup.profile_id
    assert dup_ref.template_id != imp_ref.template_id
    assert (clean_paths.calibration_templates_dir / dup_ref.template_rel_path).exists()


def test_update_existing_reference_fails_on_missing_png_and_rolls_back(tmp_path: Path) -> None:
    paths = _make_paths(tmp_path)
    svc = CalibrationService(paths)
    profile = svc.create_profile("P1", "", None)
    img = _sample_bgr(9)
    ref = svc.save_new_reference(
        profile=profile,
        element_id="forge.auto_button",
        image_bgr=img,
        x=10,
        y=10,
        width=40,
        height=40,
        source_image_id=compute_image_source_id(img),
    )

    tpl_path = paths.calibration_templates_dir / ref.template_rel_path
    orig_bytes = tpl_path.read_bytes()

    # Rollback when profile save fails
    with (
        patch.object(svc.profiles_repo, "save", side_effect=StorageError("disk full")),
        pytest.raises(StorageError, match="PNG anterior restaurado"),
    ):
        svc.update_existing_reference(
            profile=profile,
            reference_id=ref.reference_id,
            image_bgr=img,
            x=20,
            y=20,
            width=40,
            height=40,
        )
    assert tpl_path.read_bytes() == orig_bytes
    assert ref.x == 10

    # Missing PNG blocks metadata update
    tpl_path.unlink()
    with pytest.raises(StorageError, match="não encontrado"):
        svc.update_existing_reference(profile=profile, reference_id=ref.reference_id, notes="x")
