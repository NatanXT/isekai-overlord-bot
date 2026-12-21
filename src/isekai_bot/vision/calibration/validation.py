"""Compatibility validation for calibration profiles against live or target windows."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from isekai_bot.platform.windows.window_models import WindowInfo
from isekai_bot.vision.calibration.models import (
    CALIBRATION_PROFILE_SCHEMA_VERSION,
    CalibrationProfile,
    CompatibilityStatus,
)


@dataclass(frozen=True, slots=True)
class CompatibilityReport:
    """Detailed compatibility classification for a calibration profile."""

    status: CompatibilityStatus
    reasons: tuple[str, ...]
    warnings: tuple[str, ...]


def compute_aspect_ratio(width: int, height: int) -> str:
    if width <= 0 or height <= 0:
        return "0:0"
    from math import gcd

    divisor = gcd(width, height)
    return f"{width // divisor}:{height // divisor}"


def validate_profile_compatibility(
    profile: CalibrationProfile,
    window: WindowInfo | None,
    expected_process_names: Sequence[str] = ("IsekaiWaifuOverlord.exe",),
) -> CompatibilityReport:
    """Classify profile compatibility without relying on window title alone."""
    reasons: list[str] = []
    warnings: list[str] = []

    if profile.schema_version != CALIBRATION_PROFILE_SCHEMA_VERSION:
        reasons.append(f"Versão de schema incompatível ({profile.schema_version}).")
        return CompatibilityReport(
            CompatibilityStatus.INCOMPATIBLE, tuple(reasons), tuple(warnings)
        )

    expected_set = {p.strip().lower() for p in expected_process_names if p.strip()}
    if profile.game_process_name.strip().lower() not in expected_set:
        reasons.append(
            f"Processo do perfil ({profile.game_process_name}) difere do executável esperado."
        )
        return CompatibilityReport(
            CompatibilityStatus.INCOMPATIBLE, tuple(reasons), tuple(warnings)
        )

    if window is None:
        if profile.client_width <= 0 or profile.client_height <= 0:
            return CompatibilityReport(
                CompatibilityStatus.UNKNOWN,
                ("Perfil ainda sem resolução de referência definida e nenhuma janela conectada.",),
                (),
            )
        return CompatibilityReport(
            CompatibilityStatus.UNKNOWN,
            ("Nenhuma janela conectada para comparar; calibração offline disponível.",),
            (),
        )

    win_proc = (window.identity.process_name or "").strip().lower()
    if win_proc != profile.game_process_name.strip().lower():
        reasons.append(
            f"Processo conectado ({window.identity.process_name or 'Desconhecido'}) "
            f"é incompatível com o perfil ({profile.game_process_name})."
        )
        return CompatibilityReport(
            CompatibilityStatus.INCOMPATIBLE, tuple(reasons), tuple(warnings)
        )

    if profile.client_width <= 0 or profile.client_height <= 0:
        warnings.append("Perfil novo sem resolução de referência; capture uma imagem para fixar.")
        return CompatibilityReport(
            CompatibilityStatus.REVIEW_REQUIRED,
            ("Resolução de referência do perfil ainda não foi definida.",),
            tuple(warnings),
        )

    w_cw = window.geometry.client_width
    w_ch = window.geometry.client_height
    if w_cw != profile.client_width or w_ch != profile.client_height:
        win_ar = compute_aspect_ratio(w_cw, w_ch)
        if win_ar != profile.aspect_ratio:
            warnings.append(
                f"Proporção alterada ({profile.aspect_ratio} -> {win_ar}). Coordenadas normalizadas não garantem precisão."
            )
        warnings.append(
            f"Resolução atual ({w_cw}x{w_ch}) difere do perfil ({profile.client_width}x{profile.client_height}). Revisão visual obrigatória."
        )
        return CompatibilityReport(
            CompatibilityStatus.REVIEW_REQUIRED,
            ("Resolução da área cliente difere da referência do perfil.",),
            tuple(warnings),
        )

    win_dpi = window.monitor.dpi_x if window.monitor else None
    if profile.dpi is not None and win_dpi is not None and profile.dpi != win_dpi:
        warnings.append(f"DPI alterado ({profile.dpi} -> {win_dpi}). Revise as regiões.")
        return CompatibilityReport(
            CompatibilityStatus.REVIEW_REQUIRED,
            ("DPI do monitor difere da calibração original.",),
            tuple(warnings),
        )

    return CompatibilityReport(
        CompatibilityStatus.COMPATIBLE,
        ("Processo, resolução e DPI compatíveis com o perfil.",),
        (),
    )
