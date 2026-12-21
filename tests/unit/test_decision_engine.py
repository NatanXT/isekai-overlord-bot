"""Unit tests for dry-run DecisionEngine proposals and fail-closed pauses."""

from __future__ import annotations

from isekai_bot.vision.recognition.decision_engine import DecisionEngine
from isekai_bot.vision.recognition.models import (
    ArrowClassification,
    BoundingBox,
    ElementRecognitionResult,
    GameScreenState,
    GameStateSnapshot,
    IndicatorAnalysisResult,
    ProposedActionType,
    RarityRecognitionResult,
    RaritySelectorState,
    RecognitionStatus,
)


def _det(eid: str) -> ElementRecognitionResult:
    return ElementRecognitionResult(
        element_id=eid,
        friendly_name=eid,
        status=RecognitionStatus.DETECTED,
        detected_box=BoundingBox(10, 10, 40, 20),
        score=0.95,
    )


def test_decision_engine_proposes_dry_run_actions_across_states() -> None:
    eng = DecisionEngine()

    s_idle = GameStateSnapshot(
        state=GameScreenState.FORGE_IDLE,
        reason="idle",
        session_id="s1",
        frame_id="f1",
        frame_width=800,
        frame_height=600,
        element_results={"forge.auto_button": _det("forge.auto_button")},
    )
    d_idle = eng.decide(s_idle)
    assert d_idle.action == ProposedActionType.PROPOSE_OPEN_AUTO
    assert d_idle.dry_run_only is True

    s_upgrade = GameStateSnapshot(
        state=GameScreenState.EQUIPMENT_COMPARISON,
        reason="comp",
        session_id="s1",
        frame_id="f2",
        frame_width=800,
        frame_height=600,
        element_results={"equipment.equip_button": _det("equipment.equip_button")},
        indicator_result=IndicatorAnalysisResult(
            classification=ArrowClassification.UPGRADE,
            green_ratio=0.3,
            red_ratio=0.0,
            up_score=0.9,
            down_score=0.1,
            reason="green up",
        ),
    )
    d_eq = eng.decide(s_upgrade)
    assert d_eq.action == ProposedActionType.PROPOSE_EQUIP
    assert d_eq.dry_run_only is True

    s_downgrade = GameStateSnapshot(
        state=GameScreenState.EQUIPMENT_COMPARISON,
        reason="comp",
        session_id="s1",
        frame_id="f3",
        frame_width=800,
        frame_height=600,
        element_results={"equipment.sell_button": _det("equipment.sell_button")},
        indicator_result=IndicatorAnalysisResult(
            classification=ArrowClassification.DOWNGRADE,
            green_ratio=0.0,
            red_ratio=0.3,
            up_score=0.1,
            down_score=0.9,
            reason="red down",
        ),
    )
    d_sell = eng.decide(s_downgrade)
    assert d_sell.action == ProposedActionType.PROPOSE_SELL
    assert d_sell.dry_run_only is True


def test_decision_engine_pauses_on_ambiguity_or_incompatibility() -> None:
    eng = DecisionEngine()
    s_ambig = GameStateSnapshot(
        state=GameScreenState.EQUIPMENT_COMPARISON,
        reason="comp",
        session_id="s1",
        frame_id="f4",
        frame_width=800,
        frame_height=600,
        indicator_result=IndicatorAnalysisResult(
            classification=ArrowClassification.AMBIGUOUS,
            green_ratio=0.2,
            red_ratio=0.2,
            up_score=0.5,
            down_score=0.5,
            reason="mixed",
        ),
    )
    d = eng.decide(s_ambig)
    assert d.action == ProposedActionType.PAUSE
    assert d.requires_pause is True
    assert d.dry_run_only is True

    s_incompat = GameStateSnapshot(
        state=GameScreenState.INCOMPATIBLE_STATE,
        reason="res mismatch",
        session_id="s1",
        frame_id="f5",
        frame_width=800,
        frame_height=600,
        is_compatible=False,
    )
    d2 = eng.decide(s_incompat)
    assert d2.action == ProposedActionType.PAUSE
    assert d2.requires_pause is True


def test_decision_engine_enforces_rarity_and_max_hammers_before_start() -> None:
    eng = DecisionEngine()
    base_elements = {
        "forge.auto_dialog": _det("forge.auto_dialog"),
        "forge.rarity_selector": _det("forge.rarity_selector"),
        "forge.hammer_max_button": _det("forge.hammer_max_button"),
        "forge.start_button": _det("forge.start_button"),
        "rarity.legendary": _det("rarity.legendary"),
    }

    # 1. Selector closed -> must propose opening selector
    snap_closed = GameStateSnapshot(
        state=GameScreenState.AUTO_FORGE_MENU,
        reason="menu",
        session_id="s1",
        frame_id="f6",
        frame_width=800,
        frame_height=600,
        element_results=base_elements,
        rarity_result=RarityRecognitionResult(
            state=RaritySelectorState.SELECTOR_CLOSED,
            desired_rarity_id="rarity.legendary",
            desired_rarity_label="Lendário",
            selector_box=BoundingBox(10, 10, 40, 20),
        ),
    )
    d1 = eng.decide(
        snap_closed, selected_rarity_element_id="rarity.legendary", max_hammers_selected=False
    )
    assert d1.action == ProposedActionType.PROPOSE_SELECT_RARITY
    assert d1.target_element_id == "forge.rarity_selector"

    # 2. Rarity selected, but max_hammers_selected=False -> must NOT propose start!
    snap_rarity_ok = GameStateSnapshot(
        state=GameScreenState.AUTO_FORGE_MENU,
        reason="menu",
        session_id="s1",
        frame_id="f7",
        frame_width=800,
        frame_height=600,
        element_results=base_elements,
        rarity_result=RarityRecognitionResult(
            state=RaritySelectorState.DESIRED_SELECTED,
            desired_rarity_id="rarity.legendary",
            desired_rarity_label="Lendário",
        ),
    )
    d2 = eng.decide(
        snap_rarity_ok, selected_rarity_element_id="rarity.legendary", max_hammers_selected=False
    )
    assert d2.action == ProposedActionType.PROPOSE_SELECT_MAX_HAMMERS
    assert d2.target_element_id == "forge.hammer_max_button"

    # 3. Rarity selected AND max_hammers_selected=True -> PROPOSE_START_FORGE
    d3 = eng.decide(
        snap_rarity_ok, selected_rarity_element_id="rarity.legendary", max_hammers_selected=True
    )
    assert d3.action == ProposedActionType.PROPOSE_START_FORGE

    # 4. REVIEW_REQUIRED blocks operational proposal
    snap_rev = GameStateSnapshot(
        state=GameScreenState.FORGE_IDLE,
        reason="ok",
        session_id="s1",
        frame_id="f8",
        frame_width=800,
        frame_height=600,
        is_compatible=True,
        compatibility_status="REVIEW_REQUIRED",
        element_results={"forge.auto_button": _det("forge.auto_button")},
    )
    d4 = eng.decide(snap_rev)
    assert d4.action == ProposedActionType.PAUSE

    # 5. Offline analysis is isolated
    snap_off = GameStateSnapshot(
        state=GameScreenState.FORGE_IDLE,
        reason="ok",
        session_id="offline",
        frame_id="f9",
        frame_width=800,
        frame_height=600,
        is_offline=True,
        element_results={"forge.auto_button": _det("forge.auto_button")},
    )
    d5 = eng.decide(snap_off)
    assert d5.is_offline is True
    assert "OFFLINE" in d5.execution_blocked_reason
