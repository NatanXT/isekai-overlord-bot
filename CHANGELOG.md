# Changelog

Todas as alterações notáveis deste projeto serão documentadas neste arquivo.

## [R0.1.0-Z.9] — 2026-12-22 (Release Candidate 10 — `0.1.0rc10`)

### Reconhecimento Visual Adaptativo e Automação Unificada
- **Z9-01 (`template_matcher.py`, `recognition_service.py`, `models.py`):** Implementada busca hierárquica em 4 níveis (`level1_expected` → `level2_expanded` → `level3_context` → `level4_multiscale` `[0.95, 1.05]`), preservando `calibrated_box` e bloqueando candidatos ambíguos.
- **Z9-02 (`template_matcher.py`, `recognition_service.py`):** Adicionado `match_gray_border_masked()` para `forge.rarity_selector`, mascarando texto e cor variáveis do miolo e preservando contorno e seta de abertura.
- **Z9-03 & Z9-07 (`game_state_detector.py`):** Lookup contextual dinâmico com expansão vertical para `equipment.sell_button` / `equipment.equip_button`, deslocamento relativo da região do indicador e classificação multi-evidência de `AUTO_FORGE_MENU` e `EQUIPMENT_COMPARISON`.
- **Z9-04 (`forge_workflow.py`, `automation_controller.py`):** Prazo padrão de `WAITING_FOR_GAME_FOCUS` ampliado para `30.0s`, com cancelamento imediato por `F8` e estabilização pós-retorno de foco.
- **Z9-05 (`automation_panel.py`):** Três modalidades unificadas no painel principal (**Preparar (sem consumir)**, **Iniciar forja**, **Ciclo contínuo**), com **Testar abertura do Auto** na área avançada.
- **Z9-06 (`diagnostics_controller.py`, `main_window.py`, `detection_overlay.py`):** Adicionado `capture_preview_result()`, corrigido `_capture_automation_preview()`, implementado `DetectionOverlay.render_frame()` e distinção visual entre `calibrated_box` e `detected_box`.

## [R0.1.0-Z.8] — 2026-12-22 (Release Candidate 9 — `0.1.0rc9`)

### Consolidado e Corrigido (Resolução de Conflitos, Portabilidade e Recuperação Operacional)
- **Consolidação Git e Portabilidade (`scripts/run.ps1`, `scripts/common.ps1`, `.gitignore`, `src/isekai_bot/review/`):** Resolução semântica dos conflitos entre `R0.1.0-A.3` e `R0.1.0-Z.7`; `run.ps1` consolidado como ponto de entrada único com fingerprint SHA-256, logs de bootstrap em `%LOCALAPPDATA%\IsekaiOverlordBot\logs\bootstrap.log` e restauração do pacote `isekai_bot.review` (com `collect_allowlisted_files` e inclusão de `packaging/`).
- **Z8-01 (`guided_calibration_view.py`):** Corrigido `_on_test_recognition()` com argumentos nomeados (`frame_bgr`, `profile`, `element_id`) e verificação `res.status == RecognitionStatus.DETECTED`.
- **Z8-02 (`main_window.py`, `automation_panel.py`):** Corrigido `_recognize_automation_preview()` com `detect_state(frame_bgr=..., profile=..., selected_rarity_element_id=...)`, snapshot thread-safe da raridade, registro/propagação de erros e descarte ao trocar raridade/desativar prévia.
- **Z8-03 (`recognition_service.py`, `game_state_detector.py`):** Adicionado `search_region_override` e `_apply_contextual_rarity_lookup()` para confirmar raridades no seletor fechado (`forge.rarity_selector`) ou na lista aberta (`forge.rarity_options_region`) mesmo quando mudam de posição.
- **Z8-04 (`hammer_analyzer.py`, `models.py`):** Invalidada leitura numérica parcial em `extract_quantity()` (evitando truncamento de dígitos) e separadas `availability_confidence` e `quantity_confidence`.
- **Z8-05 e Preparação sem Consumo (`forge_workflow.py`, `automation_controller.py`, `automation_panel.py`):** Adicionado `dry_prepare_only=True` no motor real e botão **Preparar (sem consumir)** na área avançada, encerrando antes de `START_FORGE`.

## [R0.1.0-Z.7] — 2026-12-21 (Release Candidate 8 — `0.1.0rc8`)

### Simplificado e Corrigido (Recuperação Operacional e Auditoria Z.6)
- **Experiência inicial direta (`main_window.py`, `calibration_panel.py`, `automation_panel.py`):** Abertura padrão na aba **Automação** com logs recolhidos, conexão automática ao iniciar com janela única válida, carregamento automático do último/único perfil compatível e botão direto **Calibrar jogo**.
- **Calibração rápida por 7 telas (`guided_wizard.py`, `guided_calibration_view.py`):** `QUICK_SCREEN_STEPS` agrupa múltiplos elementos na mesma captura (*Menu Auto*, *Lista de raridades*, *Equipamento melhor*), exigindo todas as referências obrigatórias da tela para conclusão (`Z7-01`) e permitindo salto direto para qualquer elemento adicional faltante.
- **Persistência confirmada antes de avançar (`calibration_controller.py`, `guided_calibration_view.py`):** `save_new_reference_async(..., on_completed=...)` cancela se a seleção/imagem mudar e só avança para o próximo elemento/tela após confirmação real da gravação (`Z7-02`).
- **Segurança visual e captura (`game_state_detector.py`, `screen_capture.py`):** `_inspect_rarity_state()` exige alinhamento espacial abaixo de `forge.rarity_selector` ou `forge.rarity_options_region` (`Z7-03`), e `ScreenCaptureService.capture_window()` rejeita capturas cuja geometria mudou ou que falharam na revalidação pós-captura (`Z7-04`).
- **Prévia ao vivo em background (`automation_panel.py`):** Captura e reconhecimento executam em `ThreadPoolExecutor` dedicado com proteção contra sobreposição e descarte por geração/perfil/HWND (`Z7-05`).
- **Mensagens acionáveis (`forge_workflow.py`):** Falhas de confirmação de raridade informam explicitamente em PT-BR que nenhum martelo foi consumido.

## [R0.1.0-Z.6] — 2026-12-21 (Release Candidate 7 — `0.1.0rc7`)

### Adicionado e Corrigido (Calibração Visual Guiada e Simplificação Operacional)
- **Correção definitiva do reset de elemento (`calibration_panel.py`, `guided_calibration_view.py`):** `_refresh_element_list()` preserva `selected_element_id` independentemente da mudança de contagem (`[N ref]`), `_on_references_updated()` preserva a amostra selecionada e `_on_active_profile_changed()` não sobrescreve o elemento selecionado quando o usuário está no **Laboratório avançado**.
- **Modo guiado padrão em 12 etapas (`guided_calibration_view.py`, `guided_wizard.py`):** Jornada passo a passo em PT-BR com **Capturar jogo (`F9`)**, contagem regressiva cancelável, **Reutilizar captura**, **Sugerir região** contextual (`SmartCalibrationSuggester.suggest_for_step()`), **Testar reconhecimento**, **Salvar referência** (permanece na etapa), **Salvar e avançar**, **Pular por enquanto** (`SKIPPED`) e persistência do progresso por perfil (`guided_progress.json`).
- **Catálogo semântico em PT-BR (`catalog.py`, `models.py`):** Nomes amigáveis sem prefixo técnico por padrão no catálogo e instruções de preparação, captura, recorte, estado esperado e critério de validação para cada elemento.
- **Integração e pendências da auditoria (`main_window.py`, `automation_panel.py`, `historical_capture_dialog.py`, `action_button.py`, `scripts/run.ps1`):** Sincronização compartilhada do perfil ativo com persistência de `last_profile_id`, botão **Calibrar pendências** direcionando para a etapa faltante, prévia ao vivo da Automação com reconhecimento real (`recognize_preview_fn`), remoção dos últimos `CTkOptionMenu` e bootstrap automático no `run.ps1`.

## [R0.1.0-Z.5] — 2026-12-21 (Release Candidate 6 — `0.1.0rc6`)

### Corrigido e Aprimorado (Inteligência Visual, Estabilidade Operacional e UI/UX)
- **Conexão idempotente e controles diretos (`diagnostics_controller.py`, `automation_panel.py`):** `detect_game_async()` preserva a janela e o `session_id` quando a sessão ativa permanece válida, desconecta e reconecta automaticamente quando a janela anterior é encerrada, e expõe **Detectar / Conectar** e **Desconectar** na aba **Automação**.
- **Captura resistente à sobreposição (`screen_capture.py`, `image_models.py`, `capture_storage.py`):** Adicionado `Win32PrintWindowBackend` (`PW_RENDERFULLCONTENT`) com fallback transparente para `MssScreenBackend` em caso de falha ou frame preto (`is_frame_black`), registrando `capture_backend` no `CaptureResult` e no manifesto de capturas.
- **Raridade contextual e polling estabilizado (`game_state_detector.py`, `forge_workflow.py`):** `_inspect_rarity_state()` reconhece lista aberta por múltiplas opções `rarity.*` ou opção posicionada abaixo de `forge.rarity_selector` (sem depender exclusivamente de `forge.rarity_options_region`), acompanhada de polling de 3 capturas em `OPEN_RARITY_SELECTOR` e `SELECT_RARITY`.
- **Seletor de perfil e prévia ao vivo (`automation_panel.py`, `main_window.py`, `config.py`):** Seletor de perfil na aba **Automação** sincronizado bidirecionalmente com **Calibração visual** (bloqueado durante execução), persistência de `last_profile_id` e prévia ao vivo recolhível com `DetectionOverlay`.
- **Modais, dropdowns e sugestão de ROIs (`custom_dialogs.py`, `styled_dropdown.py`, `smart_suggester.py`, `calibration_panel.py`):** `CustomConfirmDialog` com `CTkScrollableFrame` e rodapé fixo, `StyledDropdown` em substituição aos menus padrão nas abas principais, e **Sugerir regiões** via contornos OpenCV sem gravação automática.

## [R0.1.0-Z.4] — 2026-12-20 (Release Candidate 5 — `0.1.0rc5`)

### Corrigido e Simplificado (Desbloqueio Operacional)
- **Jornada principal simplificada (`automation_panel.py`, `calibration_panel.py`, `main_window.py`):** Botão **Testar abertura do Auto** movido para a área principal de controles (acima de **Iniciar forja** e **Ciclo contínuo**), exibição objetiva da prontidão (`Pronto` / `Aguardando configuração` / `Bloqueado`) com pendências específicas em PT-BR e atalho direto **Calibrar pendências** / **Voltar para Automação**.
- **Desabilitação definitiva do caminho legado na execução real (`forge_workflow.py`):** `assess_forge_readiness()` exige `Seletor de martelos` + `Lista de martelos` (não aceita mais `forge.hammer_max_button`), e `ForgeWorkflowEngine.run()` bloqueia `forge.hammer_max_button` na execução real e quando há limite/orçamento configurado.
- **Assistente guiado (`guided_wizard.py`):** Incluída `forge.hammer_quantity_region` nos requisitos de **Configurar martelos**.

## [R0.1.0-Z.3] — 2026-12-19 (Release Candidate 4 — `0.1.0rc4`)

### Corrigido (Estabilização Final Pré-Homologação)
- **Validação de limites e reserva de orçamento (`automation_panel.py`, `automation_guard.py`, `forge_workflow.py`, `models.py`):** Rejeição explícita de valores inválidos (`<= 0` ou não numéricos) na UI e no backend (nunca convertidos silenciosamente em ilimitado), aplicação de `max_total_hammers` também na execução única, exibição da quantidade máxima efetivamente permitida no modal e reserva preventiva (`hammers_reserved`) antes de `START_FORGE` não liberada em resultados inconclusivos.
- **Restrição do caminho legado (`forge_workflow.py`):** `forge.hammer_max_button` bloqueado na execução real e em execuções com limite numérico sem leitura positiva confirmada (`estimated_count > 0`).
- **Consistência em duas capturas nos equipamentos (`forge_workflow.py`):** `evaluate_and_handle_equipment()` exige consistência da seta e região em 2 capturas consecutivas antes de `EQUIP_ITEM` / `SELL_ITEM` e pós-condição estrita em `(FORGE_IDLE, AUTO_FORGE_MENU, NO_RESOURCES)`.

## [R0.1.0-Z.2] — 2026-12-19 (Release Candidate 3 — `0.1.0rc3`)

### Corrigido (Correções Residuais Pré-Homologação)
- **Orçamento total de martelos (`forge_workflow.py`, `automation_panel.py`):** Cálculo do saldo restante (`remaining_budget`) antes de cada nova forja no ciclo contínuo, propagação para `single_auth.max_hammer_limit`, bloqueio de opções acima do saldo e exposição do campo **Limite total de martelos** na UI e no modal de autorização.
- **Deduplicação entre telas (`forge_workflow.py`):** Identidade persistente da ocorrência entre `EQUIPMENT_FOUND` e `EQUIPMENT_COMPARISON`, evitando contagem dupla durante a transição.
- **Replay Offline UI (`recognition_controller.py`, `recognition_panel.py`):** Adicionada propriedade `recognition_service` em `RecognitionController` e corrigida chamada `self._selected_rarity()` em `_on_replay_files()`.
- **Sincronização do Assistente Guiado (`guided_wizard.py`, `calibration_panel.py`, `main_window.py`):** Uso da raridade operacional e da política de equipamentos selecionadas na aba **Automação** como fonte de verdade do assistente.
- **Verificações finais:** Bloqueio do caminho legado `forge.hammer_max_button` sem leitura numérica confirmada quando há limite/execução real e polling pós-`START_FORGE` em até 3 intervalos durante `LOADING`.

## [R0.1.0-Z.1] — 2026-12-19 (Release Candidate 2 — `0.1.0rc2`)

### Corrigido (Auditoria Pré-Homologação Real)
- **Assistente guiado (`guided_wizard.py`, `calibration_panel.py`):** Corrigida assinatura de `next_step()`, uso de `instruction_pt`, suporte dinâmico à raridade selecionada, verificação de integridade do PNG no disco e confirmação de alterações não salvas antes da troca de elemento.
- **Martelos e raridade (`hammer_analyzer.py`, `game_state_detector.py`, `forge_workflow.py`):** Adicionado `extract_quantity()` (leitura numérica local por template de dígitos OpenCV), bloqueio de seleção sem quantidade confirmada, confirmação pós-fechamento no campo, captura obrigatória imediatamente antes de `START_FORGE` e exigência de `selector_box` fechado para `DESIRED_SELECTED`.
- **Ciclo contínuo e equipamentos (`forge_workflow.py`):** Avaliação garantida do último equipamento ao atingir `max_cycles`, deduplicação de ocorrências em `OBSERVE_ONLY`, bloqueio de nova forja sobre forja pendente, contadores (`forges_started`, `forges_confirmed`, `hammers_consumed`), limite `max_total_hammers`, preservação de `_stopped`/`_paused` entre ciclos (`reset_flags=False`) e validação estrita das transições pós-ação de `EQUIP_ITEM`/`SELL_ITEM`.
- **Prontidão, UI e empacotamento (`exporter.py`, `automation_panel.py`, `recognition_panel.py`, `session_history.py`):** Prontidão específica por `EquipmentPolicy`, acesso na UI a **Histórico de sessões** e **Replay offline...**, backup de `automation_sessions.json` corrompido, limite de `_seen_action_ids` em `ActionExecutor` e inclusão de `packaging/` no exportador de auditoria.

## [R0.1.0-Z] — 2026-12-19 (Release Candidate 1 — `0.1.0rc1`)

### Adicionado e Consolidado (R0.1.0-E até R0.1.0-Z)
- **Correções residuais da D.2 (Bloco 1):** `HammerDropdownAnalyzer.classify_slot_availability_detailed()` diferenciando `AVAILABLE`, `BLOCKED` e `INCONCLUSIVE`; `_inspect_rarity_state()` exigindo `forge.rarity_options_region` para classificar lista aberta; `max_hammer_limit` rejeitando opções com quantidade desconhecida; eliminação de alvo sintético `score=1.0` na seleção de martelos; e imposição obrigatória de `F8` em `AutomationGuard` quando `is_real_backend=True`.
- **Gestão de equipamentos (`R0.1.0-E`):** `EquipmentPolicy` (`OBSERVE_ONLY`, `RECOMMEND_ONLY`, `AUTO_EQUIP`, `AUTO_SELL`, `FULL_MANAGEMENT`), `OPEN_EQUIPMENT`, `EQUIP_ITEM`, `SELL_ITEM`, validação estrita de seta (`UPGRADE` vs. `DOWNGRADE`) no `ClickValidator` e prevenção de clique duplicado se a comparação permanecer aberta.
- **Ciclo contínuo e observabilidade (`R0.1.0-L`, `R0.1.0-O`):** `ForgeWorkflowEngine.run_continuous()` com limites explícitos (`max_cycles`, `max_duration_s`, `max_equipments`), prioridade para equipamentos pendentes, contadores de sessão no `ExecutionStatusCard` e persistência atômica limitada em `SessionHistoryStore`.
- **Assistente guiado e replay offline (`R0.1.0-I`, `R0.1.0-K`):** `GuidedCalibrationWizard` integrado à aba **Calibração visual** e `OfflineReplayRunner` para validação estritamente offline de sequências de frames.
- **Empacotamento e documentação (`R0.1.0-H`, `R0.1.0-W`, `R0.1.0-X`):** `packaging/isekai_bot.spec`, `scripts/build-exe.ps1`, `docs/USER_GUIDE.md`, `docs/MASTER_PLAN.md`, `docs/IMPLEMENTATION_STATUS.md`, `docs/TRACEABILITY_MATRIX.md` e `docs/KNOWN_LIMITATIONS.md`.

## [R0.1.0-D.2] — 2026-12-19

### Adicionado e Corrigido (Primeira Forja Autônoma e UX em PT-BR)
- **Seletor e lista de martelos (`HammerDropdownAnalyzer`):** Adicionados `forge.hammer_selector` (*Seletor de martelos*) e `forge.hammer_options_region` (*Lista de martelos*) no catálogo, diferenciando opções disponíveis de opções bloqueadas/desabilitadas (por brilho/vermelho) e suportando as estratégias `Máximo disponível` e `Quantidade personalizada` com compatibilidade retroativa para `forge.hammer_max_button`.
- **Sincronização de `F8` e prontidão:** Registro da tecla global `F8` passou a ser pré-requisito para execução real (`require_hotkey=True`); acionar `F8` revoga automaticamente a autorização real e atualiza a UI sem exigir clique manual em atualizar prontidão.
- **Prioridade `NO_RESOURCES` vs. Equipamentos:** `EQUIPMENT_COMPARISON` e `EQUIPMENT_FOUND` agora precedem `state.no_resources` no `GameStateDetector`.
- **UX simplificada em PT-BR (`AutomationPanel`, `ExecutionStatusCard`, `ElementCatalog`):** Aba `Automação` reorganizada com conexão direta, configuração da forja, controles principais com motivo de bloqueio, configurações avançadas recolhíveis, sincronização de raridade com `Reconhecimento visual` e etapas em PT-BR acessível.

## [R0.1.0-D.1] — 2026-12-19

### Corrigido (Auditoria Pré-Homologação da Automação Real)
- **Espera passiva de foco (`WAITING_FOR_GAME_FOCUS`):** `ForgeWorkflowEngine` aguarda o usuário retornar à janela do jogo (sem forçar `SetForegroundWindow`), com timeout configurável e suporte a pausa/F8, realizando nova captura somente após foco confirmado (e também após confirmação manual de martelos e retomadas).
- **Blindagem do `ClickValidator`:** Corrigidos os 4 desvios da auditoria: validação estrita de coordenada e bounding box dentro da área cliente, correspondência entre sessão autorizada/janela/captura/requisição, correspondência entre `element_result.element_id` e `target_element_id`, e compatibilidade ação × estado visual × elemento (além de origem, monitor e DPI).
- **Confirmação contextual de raridade:** `_inspect_rarity_state()` valida sobreposição/proximidade espacial com `forge.rarity_selector` e `forge.rarity_options_region`, classificando detecções fora de contexto como `INCONCLUSIVE`.
- **Segurança de `START_FORGE`, `SendInput` e emergência:** Pós-condição de `START_FORGE` não aceita mais `FORGE_IDLE`/`LOADING`/`NO_RESOURCES` como sucesso automático; `WindowsInputBackend` envia `LEFTUP` em falhas parciais (`2/3`); `AutomationController.start_workflow()` não reseta automaticamente uma parada de emergência acionada; removidos controles sem efeito na aba `Automação` e revogação automática de autorização real ao desconectar.

## [R0.1.0-D] — 2026-12-19

### Adicionado (Motor de Automação da Forja)
- **Backends de entrada (`platform/windows/input_backend.py`, `automation/input_adapter.py`):** `SimulatedInputBackend` (padrão em testes e simulação) e `WindowsInputBackend` via `SendInput` normalizado no espaço virtual (`0..65535`), desabilitado por padrão.
- **Guardas e parada de emergência (`safety/automation_guard.py`, `safety/emergency_stop.py`):** Autorização explícita de sessão e consumo de martelos, bloqueio de `SELL`/`EQUIP` na etapa D e tecla global `F8` (`RegisterHotKey`).
- **Validação pré-clique e executor (`automation/click_validation.py`, `automation/action_executor.py`):** 16 pré-condições (foco, visibilidade, `WindowFromPoint`, compatibilidade, idade do frame, bloqueio offline) e deduplicação por `action_id`.
- **Workflow da forja (`automation/forge_workflow.py`):** Máquina de estados com verificação visual antes e depois de cada clique, prontidão específica (`Testar abertura do Auto` vs. `Executar forja uma vez`) e confirmação manual assistida de martelos antes de `START_FORGE`.
- **Aba `Automação`:** `AutomationController`, `ExecutionStatusCard` e `AutomationPanel` integrados à `MainWindow`.

## [R0.1.0-C] — 2026-12-19

### Corrigido (Pendências Residuais da R0.1.0-B.2)
- **Sobreposição no painel de logs (`ToastManager`):** O container de notificações não é mais posicionado (`place`) quando vazio, eliminando o retângulo escuro sobreposto à extremidade direita do `LogPanel` recolhido.
- **Exportador de auditoria (`review/exporter.py`):** Corrigida a regra de exclusão para preservar `src/isekai_bot/review/` no pacote ZIP enquanto mantém a exclusão da pasta raiz `review/` de artefatos gerados.
- **Importação v2 (`import_profile_package`):** Remapeamento incondicional de `template_id` e `template_rel_path` resolvidos pelo repositório, com e sem colisão de `profile_id`.
- **Identidade canônica de imagens (`compute_image_source_id`):** Identificador puramente baseado em pixels e dimensões (`img_<16hex>`), independente de origem ou `capture_id`.
- **Atualização de amostras (`update_existing_reference`):** Verificação explícita da existência do PNG e rollback automático em caso de falha ao salvar metadados.
- **Compatibilidade em tempo real:** `MainWindow._on_window_updated` agora atualiza a compatibilidade do perfil ativo na calibração.

### Adicionado (Motor de Reconhecimento Visual e Modo Simulação)
- **Reconhecimento por templates (`vision/recognition/`):** `TemplateCache` (LRU limitado com validação SHA-256), `TemplateMatcher` (`TM_CCOEFF_NORMED` com guardas de variância, dimensões, finitude e ambiguidade) e `RecognitionService` (múltiplas amostras positivas, contraste negativo, prontidão do perfil e bloqueio de resoluções incompatíveis).
- **Análise de indicador e estado (`ColorAnalyzer`, `GameStateDetector`):** Classificação *fail-closed* de seta verde ascendente (`UPGRADE`) vs. vermelha descendente (`DOWNGRADE`) e detecção de estados (`FORGE_IDLE`, `AUTO_FORGE_MENU`, `EQUIPMENT_FOUND`, `EQUIPMENT_COMPARISON`, `NO_RESOURCES`, `LOADING`, `CONFIRMATION_DIALOG`, `ERROR_DIALOG`, `INCOMPATIBLE_STATE`, `UNKNOWN`).
- **Motor de decisão simulada (`DecisionEngine`):** Propostas *dry-run* (`PROPOSE_OPEN_AUTO`, `PROPOSE_SELECT_RARITY`, `PROPOSE_SELECT_MAX_HAMMERS`, `PROPOSE_START_FORGE`, `PROPOSE_OPEN_EQUIPMENT`, `PROPOSE_EQUIP`, `PROPOSE_SELL`, `WAIT`, `PAUSE`) com `dry_run_only=True`.
- **Aba `Reconhecimento visual`:** `RecognitionController`, `DetectionOverlay` não destrutivo e `RecognitionPanel` com banner permanente de simulação e monitoramento contínuo limitado (`>= 500 ms`).

## [R0.1.0-B.2] — 2026-12-19

### Corrigido (Integridade de Referências e UI/UX)
- **Modelo de referências independentes (`schema_version=2`):** Adicionada entidade `ElementReference` em `CalibrationProfile.references`, separando regiões operacionais (`elements`) de amostras individuais (`reference_id`, `roi_id`, `template_id`, `source_image_id`, PNG e coordenadas próprias). Salvar uma nova amostra não sobrescreve mais amostras anteriores.
- **Migração segura v1 → v2:** `ProfileRepository` cria backup `.v1.*.bak.json` e `CalibrationService.load_and_reconcile_profile()` recupera ROIs inequívocas ou marca amostras ambíguas como `needs_review=True` sem inventar coordenadas.
- **Responsividade e fim dos cortes:** Barra superior compacta com menu `Ações do perfil`, catálogo recolhível, inspetor lateral com `CTkScrollableFrame` + barra de ações fixa (`Salvar ROI`, `Salvar nova amostra`, `Atualizar amostra`), galeria de referências com miniatura sob demanda e abas de armazenamento com rolagem.
- **Logs recolhíveis, toasts e modais personalizados:** `LogPanel` recolhível (recolhido por padrão na calibração), `ToastManager` não bloqueante e `CustomInputDialog`/`CustomConfirmDialog` no Design System.
- **Bloqueio de salvamento inválido:** `CalibrationController` bloqueia salvamento com ROI inválida ou edição numérica pendente.

## [R0.1.0-B.1] — 2026-12-19

### Corrigido (Falhas da Validação Manual da R0.1.0-B)
- **Pan da imagem (`CalibrationCanvas`):** Adicionado modo explícito `Mover imagem` vs `Selecionar ROI` com cursor dedicado (`fleur`/`crosshair`), `<ButtonRelease-3>`, `<FocusOut>`, atalho `Espaço + arraste` e clamp de viewport para evitar perda da imagem fora da tela, sem alterar a ROI.
- **Edição numérica (`CalibrationPanel`):** Campos `X`, `Y`, `L`, `A` agora possuem sincronização bidirecional automática (debounce de 180 ms, `<Return>`, `<FocusOut>` e botão `Aplicar coordenadas`), validação explícita e trava anti-loop.
- **Prévia do recorte:** Substituída a prévia em `CTkImage`/`CTkLabel` por `tk.Label` + `ImageTk.PhotoImage` gerenciado explicitamente, com limpeza e atualização garantidas em trocas sucessivas de imagem, elemento, perfil e ROI.

### Adicionado e Aprimorado
- Botão **Capturar nova imagem** diretamente na aba `Calibração visual`.
- Seletor modal **Capturas históricas** (`HistoricalCaptureDialog`) com miniatura sob demanda, filtro de protegidas e ordenação.
- Gerenciamento completo de perfis (`Renomear`, `Arquivar`/`Restaurar`, `Excluir`, filtro de arquivados) e proteção de alterações não salvas (3 opções: `Salvar`, `Descartar`, `Cancelar`).
- Importação de perfil em 4 fases (`CalibrationService.import_profile_package`) com verificação de taxa de compressão, colisão case-insensitive no Windows, rejeição de arquivos não declarados no manifesto e rollback em caso de falha.
- Rastreamento de `image_revision` e `roi_revision` no `CalibrationController` para descarte determinístico de resultados assíncronos obsoletos.

## [R0.1.0-B] — 2026-12-18

### Adicionado
- Laboratório de calibração visual na aba **Calibração visual** (`CalibrationPanel`, `CalibrationCanvas` com zoom/pan/alças não destrutivas, `CalibrationController`).
- Módulo `isekai_bot.vision.calibration`: modelos (`CalibrationProfile`, `RegionOfInterest`, `VisualTemplate`, `CatalogElement`), geometria bidirecional (`ViewportTransform`, `crop_bgr_region`), catálogo semântico extensível, repositórios atômicos, validação de compatibilidade (`COMPATIBLE`, `REVIEW_REQUIRED`, `INCOMPATIBLE`, `UNKNOWN`) e importação/exportação segura de perfis ZIP.
- Subdiretórios dedicados `DATA_ROOT/calibration/{profiles,templates,references}` isolados da retenção FIFO.
- Documentação dedicada em `docs/CALIBRATION.md` e registro da homologação manual da etapa A.

### Corrigido (Dívida Técnica Residual da Etapa A)
- Registro explícito de propriedade de temporários (`.bot_owned_temps.json`) em `CaptureStorageManager`, preservando arquivos externos mesmo com prefixo, extensão, idade e cabeçalho PNG idênticos.
- Movimentação sem sobrescrita via `os.link` + `unlink` e relato explícito caso o rollback falhe após erro de manifesto.

## [R0.1.0-A.2] — 2026-12-18

### Segurança e Hardening de Armazenamento
- Lock entre processos em `CaptureStorageManager` migrado para lock obrigatório de sistema operacional (`msvcrt.locking` no Windows / `fcntl.flock` em POSIX), liberado automaticamente pelo kernel em encerramento abrupto.
- Validação rigorosa do manifesto (rejeita path traversal, nomes inválidos, IDs/caminhos duplicados, hashes inválidos) e verificação de tamanho + SHA-256 imediatamente antes de excluir ou mover capturas.
- Tratamento seguro de colisões em `protect_capture()` e `unprotect_capture()` com nome alternativo único (`_alt_NN`) e rollback automático caso a gravação do manifesto falhe após mover o arquivo.
- `clean_stale_temp_files()` agora exige lock ativo, ausência em `_active_temp_files`, idade mínima (`300 s`) e assinatura PNG (ou arquivo vazio), preservando temporários externos.
- `CleanupResult` agora reporta `limits_satisfied` quando falhas/inconsistências impedem restabelecer limites FIFO.
- `DELIVERY_REPORT.md` gerado pelo exportador enriquecido com resumo técnico efetivo da entrega.

## [R0.1.0-A.1] — 2026-12-18

### Corrigido
- Falso positivo na detecção automática que selecionava o navegador `chrome.exe` pelo título; identificação agora exige processo canônico (`IsekaiWaifuOverlord.exe`).
- Descarte seguro de resultados assíncronos obsoletos e invalidação explícita de `_last_capture` ao desconectar, trocar de janela ou perder identidade.

### Adicionado
- `CaptureStorageManager` com manifesto de propriedade, retenção FIFO (quantidade, MB e reserva mínima livre), proteção de capturas (`protected/`) e limpeza manual com confirmação.
- Validação rigorosa de diretórios (`validate_data_root_path`) e seleção de diretório personalizado pela aba **Armazenamento**.
- Exportador automatizado de auditoria (`isekai_bot.review.exporter` e `scripts/export-review.ps1`) + aba **Auditoria** na UI.
- `requirements.lock` (constraints geradas do ambiente real) e `.vscode/settings.json`.
- Migração automática de configuração `schema_version` `1` -> `2` e diagnóstico real de RAM do processo (`Working Set`).
- Protocolo permanente de entrega e auditoria em `AGENTS.md`.

## [R0.1.0-A.3] — 2026-12-21 (Portabilidade e Bootstrap Automático)
- `scripts/run.ps1` evoluído para ponto de entrada único com `scripts/common.ps1`: detecção automática de `.venv` ausente/incompleto/desatualizado via fingerprint SHA-256 (`.venv\.deps_fingerprint`), criação/reparo com Python 3.12 (64 bits), log de falhas em `%LOCALAPPDATA%\IsekaiOverlordBot\logs\bootstrap.log`, independência de diretório atual e suporte a caminhos com espaços/acentos.
- Correção do `.gitignore` (ancoragem na raiz) e restauração de `src/isekai_bot/review/exporter.py`.

## [R0.1.0-A] — 2026-12-18
- Fundação arquitetural inicial, identificação Win32, DPI `PerMonitorV2`, captura MSS, UI escura CustomTkinter, configurações JSON, logging rotativo, scripts PowerShell e 39 testes automatizados.
