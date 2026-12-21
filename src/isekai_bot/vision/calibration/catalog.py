"""Semantic catalog of visual elements for calibration."""

from __future__ import annotations

from collections.abc import Iterable

from isekai_bot.vision.calibration.models import CatalogElement, ElementStatus

BUILTIN_ELEMENTS: tuple[CatalogElement, ...] = (
    # Contexto de forja
    CatalogElement(
        "forge.auto_button",
        "Forja",
        "Botão Auto",
        "Botão que abre o menu de forja automática.",
    ),
    CatalogElement(
        "forge.auto_dialog",
        "Forja",
        "Janela Auto",
        "Diálogo principal de configuração da forja automática.",
    ),
    CatalogElement(
        "forge.rarity_selector",
        "Forja",
        "Seletor de raridade",
        "Controle que abre ou exibe a raridade selecionada.",
    ),
    CatalogElement(
        "forge.rarity_options_region",
        "Forja",
        "Lista de raridades",
        "Região contendo as opções de raridade disponíveis.",
    ),
    CatalogElement(
        "forge.hammer_selector",
        "Forja",
        "Seletor de martelos",
        "Controle suspenso fechado que abre a lista de quantidades de martelos.",
    ),
    CatalogElement(
        "forge.hammer_options_region",
        "Forja",
        "Lista de martelos",
        "Região da lista suspensa aberta contendo as opções de quantidade de martelos.",
    ),
    CatalogElement(
        "forge.hammer_quantity_region",
        "Forja",
        "Quantidade de martelos",
        "Região que exibe a quantidade de martelos selecionada no seletor fechado.",
    ),
    CatalogElement(
        "forge.hammer_max_button",
        "Forja",
        "Botão Máximo de martelos (legado)",
        "Referência legada caso exista botão direto de máximo no menu.",
    ),
    CatalogElement(
        "forge.start_button",
        "Forja",
        "Botão Iniciar",
        "Botão que inicia o ciclo automático.",
    ),
    # Raridades
    CatalogElement(
        "rarity.legendary",
        "Raridades",
        "Raridade: Lendário",
        "Referência visual de raridade Lendário.",
    ),
    CatalogElement(
        "rarity.mythic", "Raridades", "Raridade: Mítico", "Referência visual de raridade Mítico."
    ),
    CatalogElement(
        "rarity.sacred", "Raridades", "Raridade: Sagrado", "Referência visual de raridade Sagrado."
    ),
    # Equipamento encontrado
    CatalogElement(
        "equipment.result_region",
        "Equipamento",
        "Região de resultado",
        "Área onde aparece o equipamento obtido na forja.",
    ),
    CatalogElement(
        "equipment.result_item",
        "Equipamento",
        "Equipamento obtido",
        "Ícone/card do equipamento recém-forjado.",
    ),
    CatalogElement(
        "equipment.comparison_dialog",
        "Equipamento",
        "Janela de comparação",
        "Diálogo de comparação entre equipamento atual e novo.",
    ),
    CatalogElement(
        "equipment.new_item_name_region",
        "Equipamento",
        "Nome do novo equipamento",
        "Região do nome do novo item à esquerda do indicador.",
    ),
    CatalogElement(
        "equipment.comparison_indicator_region",
        "Equipamento",
        "Região do indicador",
        "Área à direita do nome onde aparece a seta verde/vermelha ou ausência.",
    ),
    CatalogElement(
        "equipment.indicator_up",
        "Equipamento",
        "Seta verde para cima",
        "Indicador visual positivo (equipar). Permite amostras positivas, negativas e ausentes.",
    ),
    CatalogElement(
        "equipment.indicator_down",
        "Equipamento",
        "Seta vermelha para baixo",
        "Indicador visual negativo (vender). Permite amostras positivas, negativas e ausentes.",
    ),
    CatalogElement(
        "equipment.equip_button",
        "Equipamento",
        "Botão Equipar",
        "Botão de ação para equipar o novo item.",
    ),
    CatalogElement(
        "equipment.sell_button",
        "Equipamento",
        "Botão Vender",
        "Botão de ação para vender o novo item.",
    ),
    # Estados adicionais planejados
    CatalogElement(
        "state.loading",
        "Estados",
        "Estado: Carregando",
        "Referência planejada para telas ou indicadores de carregamento.",
    ),
    CatalogElement(
        "state.unknown",
        "Estados",
        "Tela não reconhecida",
        "Determinado automaticamente quando nenhum estado conhecido é identificado (não exige calibração).",
    ),
    CatalogElement(
        "state.no_resources",
        "Estados",
        "Sem martelos disponíveis",
        "Referência opcional para aviso explícito de falta de martelos.",
    ),
    CatalogElement(
        "state.confirmation_dialog",
        "Estados",
        "Diálogo de confirmação",
        "Referência planejada para caixas de confirmação.",
    ),
    CatalogElement(
        "state.error_dialog",
        "Estados",
        "Diálogo de erro",
        "Referência planejada para alertas de erro na interface do jogo.",
    ),
)


class ElementCatalog:
    """Extensible registry of semantic UI elements."""

    def __init__(self, extra_elements: Iterable[CatalogElement] = ()) -> None:
        self._elements: dict[str, CatalogElement] = {
            e.element_id: CatalogElement(
                element_id=e.element_id,
                context=e.context,
                display_name_pt=e.display_name_pt,
                description_pt=e.description_pt,
                status=e.status,
                is_custom=e.is_custom,
                supports_polarity=e.supports_polarity,
            )
            for e in BUILTIN_ELEMENTS
        }
        for custom in extra_elements:
            self.register_custom(custom)

    def register_custom(self, element: CatalogElement) -> None:
        """Add or update a custom element (e.g. additional observed rarities)."""
        eid = element.element_id.strip()
        if not eid or "/" in eid or "\\" in eid or ".." in eid:
            raise ValueError(f"Identificador de elemento inválido: {element.element_id!r}")
        self._elements[eid] = element

    def get(self, element_id: str) -> CatalogElement | None:
        return self._elements.get(element_id)

    def all_elements(self) -> list[CatalogElement]:
        return list(self._elements.values())

    def filter_elements(
        self,
        query: str = "",
        context: str | None = None,
        status: ElementStatus | None = None,
    ) -> list[CatalogElement]:
        q = query.strip().lower()
        results: list[CatalogElement] = []
        for elem in self._elements.values():
            if context and context != "Todos" and elem.context != context:
                continue
            if status is not None and elem.status != status:
                continue
            if q and (
                q not in elem.element_id.lower()
                and q not in elem.display_name_pt.lower()
                and q not in elem.context.lower()
            ):
                continue
            results.append(elem)
        return results

    def contexts(self) -> list[str]:
        seen: list[str] = []
        for elem in self._elements.values():
            if elem.context not in seen:
                seen.append(elem.context)
        return seen


FORGE_REQUIRED_ELEMENT_IDS: tuple[str, ...] = (
    "forge.auto_button",
    "forge.auto_dialog",
    "forge.rarity_selector",
    "forge.rarity_options_region",
    "forge.hammer_selector",
    "forge.hammer_options_region",
    "forge.start_button",
)

EQUIPMENT_FUTURE_ELEMENT_IDS: tuple[str, ...] = (
    "equipment.result_region",
    "equipment.result_item",
    "equipment.comparison_dialog",
    "equipment.new_item_name_region",
    "equipment.comparison_indicator_region",
    "equipment.indicator_up",
    "equipment.indicator_down",
    "equipment.equip_button",
    "equipment.sell_button",
)

AUTOMATIC_STATE_ELEMENT_IDS: tuple[str, ...] = ("state.unknown",)


def get_element_scope_pt(element_id: str) -> str:
    """Return user-facing scope category in PT-BR."""
    if element_id in FORGE_REQUIRED_ELEMENT_IDS or element_id.startswith("rarity."):
        return "Obrigatório da forja"
    if element_id in EQUIPMENT_FUTURE_ELEMENT_IDS:
        return "Equipamentos (etapa futura)"
    if element_id in AUTOMATIC_STATE_ELEMENT_IDS:
        return "Automático (sem calibração)"
    return "Opcional"
