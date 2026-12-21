"""Dry-run operational decision engine for R0.1.0-C (proposes actions only, zero input)."""

from __future__ import annotations

from isekai_bot.vision.recognition.models import (
    ArrowClassification,
    GameScreenState,
    GameStateSnapshot,
    ProposedActionDecision,
    ProposedActionType,
    RaritySelectorState,
    RecognitionStatus,
)


class DecisionEngine:
    """Evaluates a GameStateSnapshot and proposes the next safe simulated action."""

    def decide(
        self,
        snapshot: GameStateSnapshot,
        selected_rarity_element_id: str | None = None,
        rarity_already_selected: bool = False,
        max_hammers_selected: bool = False,
    ) -> ProposedActionDecision:
        blocked_msg = (
            "Análise OFFLINE: não autorizada para a sessão ao vivo."
            if snapshot.is_offline
            else "Modo simulação (R0.1.0-C): automação de entrada desabilitada."
        )

        def _make(
            action: ProposedActionType,
            reason: str,
            target_element_id: str | None = None,
            target_box=None,
            requires_pause: bool = False,
        ) -> ProposedActionDecision:
            return ProposedActionDecision(
                action=action,
                reason=reason,
                target_element_id=target_element_id,
                target_box=target_box,
                requires_pause=requires_pause,
                dry_run_only=True,
                is_offline=snapshot.is_offline,
                execution_blocked_reason=blocked_msg,
            )

        if (
            not snapshot.is_compatible
            or snapshot.state == GameScreenState.INCOMPATIBLE_STATE
            or snapshot.compatibility_status in {"INCOMPATIBLE", "REVIEW_REQUIRED"}
        ):
            return _make(
                ProposedActionType.PAUSE,
                f"Estado/compatibilidade bloqueante ({snapshot.compatibility_status}): {snapshot.reason}",
                requires_pause=True,
            )

        if not snapshot.is_offline and (not snapshot.session_id or not snapshot.frame_id):
            return _make(
                ProposedActionType.PAUSE,
                "Sessão ou identificador de frame ausente para decisão ao vivo.",
                requires_pause=True,
            )

        if snapshot.state == GameScreenState.ERROR_DIALOG:
            return _make(
                ProposedActionType.PAUSE,
                "Diálogo de erro detectado; execução simulada pausada por segurança.",
                requires_pause=True,
            )

        if snapshot.state == GameScreenState.CONFIRMATION_DIALOG:
            return _make(
                ProposedActionType.PAUSE,
                "Diálogo de confirmação detectado; aguardando revisão humana.",
                requires_pause=True,
            )

        if snapshot.state == GameScreenState.NO_RESOURCES:
            return _make(
                ProposedActionType.PAUSE,
                "Sem martelos/recursos disponíveis.",
                requires_pause=True,
            )

        if snapshot.state == GameScreenState.LOADING:
            return _make(
                ProposedActionType.WAIT,
                "Tela de carregamento ativa; aguardar estabilização.",
                requires_pause=False,
            )

        if snapshot.state == GameScreenState.EQUIPMENT_COMPARISON:
            ind = snapshot.indicator_result
            if ind is None:
                return _make(
                    ProposedActionType.PAUSE,
                    "Comparação ativa sem análise do indicador; pausado.",
                    requires_pause=True,
                )
            if ind.classification == ArrowClassification.UPGRADE:
                equip_res = snapshot.element_results.get("equipment.equip_button")
                if (
                    equip_res is None
                    or equip_res.status != RecognitionStatus.DETECTED
                    or equip_res.detected_box is None
                ):
                    return _make(
                        ProposedActionType.PAUSE,
                        "Indicador UPGRADE detectado, mas botão Equipar não foi localizado.",
                        requires_pause=True,
                    )
                return _make(
                    ProposedActionType.PROPOSE_EQUIP,
                    f"Seta verde superior identificada ({ind.reason}).",
                    target_element_id="equipment.equip_button",
                    target_box=equip_res.detected_box,
                )
            if ind.classification == ArrowClassification.DOWNGRADE:
                sell_res = snapshot.element_results.get("equipment.sell_button")
                if (
                    sell_res is None
                    or sell_res.status != RecognitionStatus.DETECTED
                    or sell_res.detected_box is None
                ):
                    return _make(
                        ProposedActionType.PAUSE,
                        "Indicador DOWNGRADE detectado, mas botão Vender não foi localizado.",
                        requires_pause=True,
                    )
                return _make(
                    ProposedActionType.PROPOSE_SELL,
                    f"Seta vermelha inferior identificada ({ind.reason}).",
                    target_element_id="equipment.sell_button",
                    target_box=sell_res.detected_box,
                )
            return _make(
                ProposedActionType.PAUSE,
                f"Indicador inconclusivo ({ind.classification.value}): {ind.reason}",
                requires_pause=True,
            )

        if snapshot.state == GameScreenState.EQUIPMENT_FOUND:
            item_res = snapshot.element_results.get("equipment.result_item")
            if (
                item_res is None
                or item_res.status != RecognitionStatus.DETECTED
                or item_res.detected_box is None
            ):
                return _make(
                    ProposedActionType.PAUSE,
                    "Equipamento encontrado sem caixa de detecção válida.",
                    requires_pause=True,
                )
            return _make(
                ProposedActionType.PROPOSE_OPEN_EQUIPMENT,
                "Equipamento encontrado; propor abertura para comparação.",
                target_element_id="equipment.result_item",
                target_box=item_res.detected_box,
            )

        if snapshot.state == GameScreenState.AUTO_FORGE_MENU:
            # 1. Rarity precondition
            if selected_rarity_element_id and not rarity_already_selected:
                r_res = snapshot.rarity_result
                if r_res is not None and r_res.state == RaritySelectorState.DESIRED_SELECTED:
                    pass
                elif (
                    r_res is not None
                    and r_res.state == RaritySelectorState.DESIRED_AVAILABLE
                    and r_res.option_box is not None
                ):
                    return _make(
                        ProposedActionType.PROPOSE_SELECT_RARITY,
                        f"Raridade '{r_res.desired_rarity_label}' disponível no seletor; propor seleção.",
                        target_element_id=selected_rarity_element_id,
                        target_box=r_res.option_box,
                    )
                elif (
                    r_res is not None
                    and r_res.state == RaritySelectorState.SELECTOR_CLOSED
                    and r_res.selector_box is not None
                ):
                    return _make(
                        ProposedActionType.PROPOSE_SELECT_RARITY,
                        f"Seletor fechado; propor abertura para selecionar '{r_res.desired_rarity_label}'.",
                        target_element_id="forge.rarity_selector",
                        target_box=r_res.selector_box,
                    )
                else:
                    return _make(
                        ProposedActionType.PAUSE,
                        r_res.reason
                        if r_res is not None
                        else f"Raridade '{selected_rarity_element_id}' não localizada com segurança.",
                        requires_pause=True,
                    )

            # 2. Max hammers precondition (button presence alone does NOT prove selection)
            if not max_hammers_selected:
                max_res = snapshot.element_results.get("forge.hammer_max_button")
                if (
                    max_res is not None
                    and max_res.status == RecognitionStatus.DETECTED
                    and max_res.detected_box is not None
                ):
                    return _make(
                        ProposedActionType.PROPOSE_SELECT_MAX_HAMMERS,
                        "Quantidade máxima de martelos não confirmada; propor clique em Máximo.",
                        target_element_id="forge.hammer_max_button",
                        target_box=max_res.detected_box,
                    )
                return _make(
                    ProposedActionType.PAUSE,
                    "Quantidade máxima de martelos não selecionada e botão Máximo não localizado.",
                    requires_pause=True,
                )

            # 3. Start button precondition
            start_res = snapshot.element_results.get("forge.start_button")
            if (
                start_res is not None
                and start_res.status == RecognitionStatus.DETECTED
                and start_res.detected_box is not None
            ):
                return _make(
                    ProposedActionType.PROPOSE_START_FORGE,
                    "Menu Auto pronto (raridade e Máximo confirmados; leitura numérica de martelos pendente).",
                    target_element_id="forge.start_button",
                    target_box=start_res.detected_box,
                )

            return _make(
                ProposedActionType.PAUSE,
                "Menu Auto aberto, mas botão Iniciar válido não foi localizado.",
                requires_pause=True,
            )

        if snapshot.state == GameScreenState.FORGE_IDLE:
            auto_res = snapshot.element_results.get("forge.auto_button")
            if (
                auto_res is None
                or auto_res.status != RecognitionStatus.DETECTED
                or auto_res.detected_box is None
            ):
                return _make(
                    ProposedActionType.PAUSE,
                    "Botão Auto sem coordenadas válidas.",
                    requires_pause=True,
                )
            return _make(
                ProposedActionType.PROPOSE_OPEN_AUTO,
                "Forja em repouso; propor abertura do menu Auto.",
                target_element_id="forge.auto_button",
                target_box=auto_res.detected_box,
            )

        return _make(
            ProposedActionType.PAUSE,
            f"Estado desconhecido: {snapshot.reason}",
            requires_pause=True,
        )
