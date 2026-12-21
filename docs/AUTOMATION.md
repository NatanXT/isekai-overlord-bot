# Automação Operacional da Forja (`R0.1.0-D.1`)

Documentação técnica da arquitetura de automação controlada da forja automática do **Isekai Overlord Bot**.

> **Nota sobre `WAITING_FOR_GAME_FOCUS`:** Ao confirmar **Testar abertura do Auto** ou **Executar forja uma vez**, o bot entra em espera passiva (`WAITING_FOR_GAME_FOCUS`) sem forçar o primeiro plano; basta clicar na janela do jogo para que ele capture um frame novo, valide o alvo e execute a ação.
> **Limitação de limite numérico:** O campo de limite numérico máximo de martelos permanece oculto nesta versão até a implementação de leitura numérica confiável; a confirmação manual assistida permanece obrigatória em execuções reais.

## 1. Arquitetura do Motor de Automação
- **`safety/emergency_stop.py` (`EmergencyStopController`):** Controle thread-safe de parada de emergência com suporte a atalho global Win32 `F8` (`RegisterHotKey`), desabilitando imediatamente o backend real e encerrando o workflow ativo.
- **`safety/automation_guard.py` (`AutomationGuard`):** Exige autorização explícita da sessão (`real_execution_authorized=True`, `terms_confirmed=True`), bloqueia consumo de martelos sem `hammer_consumption_authorized=True`, restringe `TEST_OPEN_AUTO` a `OPEN_AUTO` e bloqueia ações fora do escopo da `R0.1.0-D` (`SELL`/`EQUIP`).
- **`platform/windows/input_backend.py` (`WindowsInputBackend`):** Utiliza exclusivamente a API documentada `SendInput` do Windows (`MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK`, `LEFTDOWN`, `LEFTUP`), normalizando coordenadas para o espaço virtual (`0..65535`) em múltiplos monitores. Permanece **desabilitado por padrão**.
- **`automation/input_adapter.py` (`SimulatedInputBackend`, `InputAdapter`):** Separa completamente a simulação (usada por padrão e em todos os testes automatizados) do backend real.
- **`automation/click_validation.py` (`ClickValidator`):** Valida 16 pré-condições antes de cada clique (autorização, pausa, parada de emergência, janela válida/visível/não minimizada/em primeiro plano, `WindowFromPoint` contra sobreposição, compatibilidade do perfil, idade do frame, bloqueio de análise offline, limites da área cliente e desktop virtual).
- **`automation/action_executor.py` (`ActionExecutor`):** Ponto único de execução com deduplicação por `action_id`, trava de ação única simultânea e logging estruturado.
- **`automation/forge_workflow.py` (`ForgeWorkflowEngine`):** Máquina de estados explícita (`PREFLIGHT_CHECK`, `OPENING_AUTO`, `VERIFYING_AUTO_MENU`, `CHECKING_RARITY`, `OPENING_RARITY_SELECTOR`, `SELECTING_RARITY`, `VERIFYING_RARITY`, `CHECKING_HAMMERS`, `SELECTING_MAX_HAMMERS`, `VERIFYING_MAX_HAMMERS`, `WAITING_USER_CONFIRMATION`, `STARTING_FORGE`, `VERIFYING_FORGE_STARTED`, `COMPLETED`, `PAUSED`, `STOPPED`, `ERROR`).

## 2. Modos de Execução
1. **Simulação (`SIMULATION`, padrão):** Avalia o estado e registra ações propostas sem mover o mouse real.
2. **Teste individual — Abrir Auto (`TEST_OPEN_AUTO`):** Exige apenas `forge.auto_button` e `forge.auto_dialog` calibrados; envia 1 clique no botão Auto e confirma a abertura do menu.
3. **Execução única da forja (`SINGLE_FORGE_RUN`):** Executa abertura do Auto, seleção/confirmação de raridade, seleção de martelos máximos (com confirmação manual assistida enquanto leitura numérica de martelos permanecer pendente) e clique único em Iniciar, encerrando após confirmar o início da forja.

## 3. Roteiros de Validação no Jogo Real
### Primeiro Clique Real (Marco D.1)
1. Abrir o jogo e conectá-lo na aba **Diagnóstico**.
2. Selecionar perfil compatível na aba **Calibração visual** e calibrar `forge.auto_button` e `forge.auto_dialog`.
3. Na aba **Automação**, conferir `Prontidão: Pronto para testar abertura do Auto`, marcar a autorização de cliques reais e clicar em **Testar abertura do Auto**.
4. Confirmar o modal e manter o jogo visível e em primeiro plano; verificar abertura do menu Auto.

### Primeira Forja Automatizada (Marco D.3)
1. Calibrar também `forge.rarity_selector`, a raridade desejada (`rarity.*`), `forge.hammer_max_button` e `forge.start_button`.
2. Selecionar a raridade desejada na aba **Automação**, autorizar cliques reais e clicar em **Executar forja uma vez**.
3. Confirmar o modal de autorização de consumo de martelos; quando solicitado em `WAITING_USER_CONFIRMATION`, confirmar visualmente no jogo e clicar em **Confirmar martelos (Manual)** para liberar o clique único em **Iniciar**.
