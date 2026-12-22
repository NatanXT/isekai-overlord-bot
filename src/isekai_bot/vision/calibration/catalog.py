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
        "Quantidade selecionada de martelos",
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
        "Raridade Lendário",
        "Referência visual da opção ou valor Lendário.",
    ),
    CatalogElement(
        "rarity.mythic",
        "Raridades",
        "Raridade Mítico",
        "Referência visual da opção ou valor Mítico.",
    ),
    CatalogElement(
        "rarity.sacred",
        "Raridades",
        "Raridade Sagrado",
        "Referência visual da opção ou valor Sagrado.",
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
        "Equipamento encontrado",
        "Ícone ou cartão do equipamento recém-forjado.",
    ),
    CatalogElement(
        "equipment.comparison_dialog",
        "Equipamento",
        "Comparação de equipamentos",
        "Diálogo de comparação entre o equipamento atual e o novo.",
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
        "Indicador verde de melhoria",
        "Seta verde para cima indicando que o novo equipamento é melhor.",
    ),
    CatalogElement(
        "equipment.indicator_down",
        "Equipamento",
        "Indicador vermelho de piora",
        "Seta vermelha para baixo indicando que o novo equipamento é inferior.",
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


_ELEMENT_GUIDANCE_PT: dict[str, tuple[str, str, str, str, str]] = {
    "forge.auto_button": (
        "Deixe o jogo na tela principal, com a janela Auto fechada.",
        "Capture a janela inteira do jogo com o botão Auto visível.",
        "Recorte apenas o botão Auto com margem mínima.",
        "Tela principal da forja com janela Auto fechada.",
        "O botão Auto deve ser reconhecido com confiança sem falsos positivos.",
    ),
    "forge.auto_dialog": (
        "Clique no botão Auto dentro do jogo e deixe a janela aberta.",
        "Capture a janela do jogo mostrando o menu Auto aberto.",
        "Selecione o título ou moldura estável do diálogo Auto.",
        "Menu Auto aberto na tela.",
        "O diálogo Auto deve ser detectado apenas quando o menu estiver aberto.",
    ),
    "forge.rarity_selector": (
        "Mantenha a janela Auto aberta e a lista de raridades fechada.",
        "Capture ou reutilize a captura da janela Auto aberta.",
        "Recorte o campo fechado que exibe a raridade atual.",
        "Seletor de raridade fechado.",
        "Deve localizar a caixa do seletor sem confundir com a lista aberta.",
    ),
    "forge.rarity_options_region": (
        "Clique no seletor de raridade dentro do jogo e deixe todas as opções visíveis.",
        "Capture a tela com a lista de raridades aberta.",
        "Selecione toda a caixa suspensa com as opções de raridade.",
        "Lista de raridades aberta.",
        "Deve englobar todas as opções visíveis da lista suspensa.",
    ),
    "forge.hammer_selector": (
        "Feche a lista de raridades e mostre o controle de quantidade de martelos.",
        "Capture ou reutilize a captura da janela Auto aberta.",
        "Recorte o seletor fechado de quantidade de martelos.",
        "Seletor de martelos fechado.",
        "Deve localizar o controle de martelos na janela Auto.",
    ),
    "forge.hammer_options_region": (
        "Clique no seletor de quantidade de martelos e deixe a lista aberta.",
        "Capture a tela com a lista de martelos aberta.",
        "Selecione toda a caixa com as quantidades de martelos.",
        "Lista de martelos aberta.",
        "Deve englobar todas as opções disponíveis e bloqueadas.",
    ),
    "forge.hammer_quantity_region": (
        "Com a lista de martelos fechada, mostre a quantidade selecionada.",
        "Capture ou reutilize a captura da janela Auto com seletor fechado.",
        "Recorte a região numérica que mostra a quantidade escolhida.",
        "Seletor de martelos fechado.",
        "Deve permitir leitura numérica consistente da quantidade.",
    ),
    "forge.start_button": (
        "Feche a lista de martelos e mostre o botão Iniciar. Não pressione o botão.",
        "Capture ou reutilize a captura da janela Auto pronta.",
        "Recorte apenas o botão Iniciar.",
        "Menu Auto aberto com botão Iniciar visível.",
        "O botão Iniciar deve ser localizado com precisão na base do menu.",
    ),
    "equipment.result_item": (
        "Quando surgir um novo equipamento durante uma partida, mostre essa tela.",
        "Capture a tela exibindo o equipamento obtido.",
        "Recorte o ícone ou cartão do equipamento encontrado.",
        "Tela de equipamento encontrado.",
        "Deve identificar o equipamento obtido para abrir a comparação.",
    ),
    "equipment.comparison_dialog": (
        "Abra manualmente a comparação de um equipamento e deixe a janela visível.",
        "Capture a janela de comparação aberta.",
        "Selecione o cabeçalho ou moldura estável da comparação.",
        "Janela de comparação aberta.",
        "Deve confirmar que a tela de comparação está aberta.",
    ),
    "equipment.comparison_indicator_region": (
        "Na comparação, mostre o nome do novo equipamento e a área à direita.",
        "Capture ou reutilize a captura da comparação.",
        "Selecione a região à direita do nome onde aparece a seta.",
        "Janela de comparação aberta.",
        "Deve delimitar exatamente o local da seta de melhoria ou piora.",
    ),
    "equipment.indicator_up": (
        "Quando encontrar um equipamento melhor, mostre a seta verde.",
        "Capture ou reutilize a comparação com seta verde.",
        "Recorte somente a seta verde ao lado do nome do novo equipamento.",
        "Comparação com equipamento superior.",
        "Deve reconhecer seta verde sem confundir com outros elementos verdes.",
    ),
    "equipment.indicator_down": (
        "Quando encontrar um equipamento inferior, mostre a seta vermelha.",
        "Capture ou reutilize a comparação com seta vermelha.",
        "Recorte somente a seta vermelha ao lado do nome do novo equipamento.",
        "Comparação com equipamento inferior.",
        "Deve reconhecer seta vermelha sem confundir com outros elementos vermelhos.",
    ),
    "equipment.equip_button": (
        "Mostre a tela de comparação com o botão Equipar visível. Não pressione.",
        "Capture ou reutilize a captura da comparação.",
        "Recorte apenas o botão Equipar.",
        "Janela de comparação aberta.",
        "Deve localizar o botão Equipar com coordenadas válidas.",
    ),
    "equipment.sell_button": (
        "Mostre a tela de comparação com o botão Vender visível. Não pressione.",
        "Capture ou reutilize a captura da comparação.",
        "Recorte apenas o botão Vender.",
        "Janela de comparação aberta.",
        "Deve localizar o botão Vender com coordenadas válidas.",
    ),
}


class ElementCatalog:
    """Extensible registry of semantic UI elements."""

    def __init__(self, extra_elements: Iterable[CatalogElement] = ()) -> None:
        self._elements: dict[str, CatalogElement] = {}
        for e in BUILTIN_ELEMENTS:
            g = _ELEMENT_GUIDANCE_PT.get(
                e.element_id,
                (
                    e.description_pt,
                    "Capture a janela do jogo no estado correspondente.",
                    "Recorte exatamente a região do elemento desejado.",
                    e.context,
                    "Referência salva e reconhecível na captura.",
                ),
            )
            self._elements[e.element_id] = CatalogElement(
                element_id=e.element_id,
                context=e.context,
                display_name_pt=e.display_name_pt,
                description_pt=e.description_pt,
                status=e.status,
                is_custom=e.is_custom,
                supports_polarity=e.supports_polarity,
                prep_instruction_pt=e.prep_instruction_pt or g[0],
                capture_instruction_pt=e.capture_instruction_pt or g[1],
                crop_instruction_pt=e.crop_instruction_pt or g[2],
                expected_state_pt=e.expected_state_pt or g[3],
                validation_criteria_pt=e.validation_criteria_pt or g[4],
                required_context_pt=e.required_context_pt or get_element_scope_pt(e.element_id),
            )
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


TERM_LABELS_PT_BR: dict[str, str] = {
    "POSITIVE": "Referência positiva",
    "NEGATIVE": "Referência negativa",
    "AVAILABLE": "Opção disponível",
    "BLOCKED": "Opção bloqueada",
    "SEARCH_REGION": "Região de busca",
    "EQUIPMENT_FOUND": "Equipamento encontrado",
    "EQUIPMENT_COMPARISON": "Comparação de equipamentos",
    "INDICATOR_UP": "Indicador verde de melhoria",
    "INDICATOR_DOWN": "Indicador vermelho de piora",
    "EQUIP_BUTTON": "Botão Equipar",
    "SELL_BUTTON": "Botão Vender",
    "START_BUTTON": "Botão Iniciar",
}
