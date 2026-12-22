# Isekai Overlord Bot

Aplicação desktop independente para diagnóstico visual, gerenciamento seguro de capturas e futura automação configurável do jogo **Isekai: Waifu Overlord** (Steam) no Windows 11.

> **Versão atual:** `R0.1.0-Z.7 — Release Candidate 8` (pacote `0.1.0rc8`) — **Simplificação Radical e Recuperação Operacional do MVP**

Consulte o [Guia Rápido do Usuário](docs/USER_GUIDE.md) para configuração passo a passo.

## Novidades da R0.1.0-Z.7 (`0.1.0rc8`)
- **Tela inicial simplificada (`MainWindow`, `CalibrationPanel`):** A aplicação abre diretamente na aba **Automação** (com logs recolhidos por padrão), realiza conexão automática na inicialização quando há uma única janela válida do jogo e carrega automaticamente o último perfil (ou o único perfil ativo).
- **Calibração rápida por 7 telas (`QUICK_SCREEN_STEPS`, `GuidedCalibrationView`):** Substitui as 12 etapas isoladas por 7 telas agrupadas (*Tela principal*, *Menu Auto*, *Lista de raridades*, *Lista de martelos*, *Equipamento encontrado*, *Equipamento melhor*, *Equipamento inferior*), permitindo calibrar múltiplos elementos na mesma captura sem exigir novas capturas por elemento.
- **Correções da auditoria Z.6 (`Z7-01` .. `Z7-05`):** Conclusão de etapa somente após todos os elementos da tela estarem válidos e navegação direta para elementos adicionais (`Z7-01`); salvamento com confirmação efetiva de persistência antes de avançar (`Z7-02`); verificação espacial estrita de lista de raridades aberta sem falsos positivos globais (`Z7-03`); rejeição de capturas com geometria alterada ou falha na revalidação pós-captura (`Z7-04`); e prévia ao vivo em thread de fundo sem bloquear a UI e com descarte de quadros obsoletos (`Z7-05`).
- **Mensagens acionáveis na forja (`ForgeWorkflowEngine`):** Erros de confirmação de raridade exibem mensagens claras em PT-BR indicando que nenhum martelo foi consumido.

## Novidades da R0.1.0-Z.6 (`0.1.0rc7`)
- **Dois modos na calibração (`CalibrationPanel`, `GuidedCalibrationView`):** Novo **Modo guiado** como padrão (12 etapas em PT-BR com captura imediata/`F9`, contagem regressiva, reutilização de capturas, sugestão contextual de ROIs e teste de reconhecimento na captura atual), preservando integralmente o **Laboratório avançado**.
- **Fim do reset para Botão Auto (`CAL-02`):** `_refresh_element_list()` e `_on_references_updated()` preservam o elemento e a amostra selecionados após salvar múltiplas referências, e o catálogo exibe nomes amigáveis em PT-BR por padrão.
- **Catálogo semântico em PT-BR (`ElementCatalog`):** Metadados completos (`prep_instruction_pt`, `capture_instruction_pt`, `crop_instruction_pt`, `expected_state_pt`, `validation_criteria_pt`) preservando os IDs existentes.
- **Progresso persistido e integração Automação ↔ Calibração (`GuidedJourneyManager`, `MainWindow`):** Progresso salvo em `guided_progress.json`, prontidão separada por funcionalidade, direcionamento direto de **Calibrar pendências** para a etapa pendente, prévia ao vivo com `DetectionOverlay` real e substituição dos `CTkOptionMenu` restantes por `StyledDropdown`.
- **Bootstrap automático (`scripts/run.ps1`):** Invocação automática de `setup.ps1` quando `.venv` ou dependências estiverem ausentes.

## Novidades da R0.1.0-Z.5 (`0.1.0rc6`)
- **Conexão idempotente e direta (`DiagnosticsController`, `AutomationPanel`):** **Detectar / Conectar** não desconecta mais uma sessão válida existente (preservando `session_id`, perfil e autorizações); reconecta automaticamente se a janela anterior foi fechada e permite **Desconectar** direto pela aba **Automação**.
- **Captura resiliente à sobreposição (`Win32PrintWindowBackend`):** `ScreenCaptureService` utiliza `PrintWindow` (`PW_RENDERFULLCONTENT`) por padrão com fallback automático para `MSS` quando a captura vier preta/inválida, além de validação explícita contra frames totalmente pretos (`is_frame_black`).
- **Seletor de perfil e visualização ao vivo na aba Automação (`AutomationPanel`, `MainWindow`):** Dropdown de perfil sincronizado com `Calibração visual` e persistido (`UiSettings.last_profile_id`), além de painel recolhível **Visualização ao vivo do jogo** com `DetectionOverlay` e botão manual **Atualizar prévia**.
- **Reconhecimento contextual de raridade (`GameStateDetector`, `ForgeWorkflowEngine`):** Detecção de lista de raridades aberta mesmo sem template estático `forge.rarity_options_region` (via múltiplas opções `rarity.*` ou opção abaixo do seletor) e polling estabilizado (3 leituras) após abrir ou selecionar raridade.
- **UI/UX unificada e calibração assistida (`StyledDropdown`, `CustomConfirmDialog`, `SmartCalibrationSuggester`):** Substituição dos menus nativos por `StyledDropdown` tematizado, modal de confirmação com corpo rolável e altura dinâmica (corrigindo corte de botões no ciclo contínuo) e botão **Sugerir regiões** na calibração sem salvamento automático.

## Novidades da R0.1.0-Z.1
- **Assistente guiado corrigido (`GuidedCalibrationWizard` / `CalibrationPanel`):** Chamada corrigida com suporte a raridade configurada, detecção de referências inválidas/PNG ausente, proteção contra perda de alterações não salvas e instruções em PT-BR.
- **Confirmação numérica de martelos e raridade (`HammerDropdownAnalyzer`, `GameStateDetector`, `ForgeWorkflowEngine`):** Leitura local de dígitos via OpenCV (`extract_quantity`), remoção do fallback posicional sem quantidade, confirmação obrigatória no campo após fechamento da lista e nova captura imediatamente antes de **Iniciar**.
- **Ciclo contínuo e equipamentos (`ForgeWorkflowEngine`):** Avaliação do último equipamento produzido quando `max_cycles` é atingido, deduplicação de ocorrências repetidas em `OBSERVE_ONLY`, detecção de forja pendente (`forge_in_progress`), limite `max_total_hammers` e pós-condições estritas para `EQUIP_ITEM`/`SELL_ITEM`.
- **Prontidão por modo, UI e exportador (`exporter.py`):** Prontidão específica por política de equipamentos, botões **Histórico de sessões** e **Replay offline...** integrados na UI, e inclusão de `packaging/isekai_bot.spec` no pacote de auditoria.

## Novidades da R0.1.0-E até R0.1.0-Z (RC1)
- **Gestão de equipamentos (`R0.1.0-E`):** Fluxo completo para abrir equipamento obtido (`OPEN_EQUIPMENT`), avaliar a seta de comparação e executar `EQUIP_ITEM` (seta verde) ou `SELL_ITEM` (seta vermelha) apenas com política configurada (`EquipmentPolicy`) e autorizações explícitas separadas (`equip_authorized`, `sell_authorized`).
- **Ciclo contínuo controlado (`R0.1.0-L`):** `ForgeWorkflowEngine.run_continuous()` com limites configuráveis (`max_cycles`, `max_duration_s`, `max_equipments`), prioridade para equipamentos pendentes, parada automática em `NO_RESOURCES` e proteção `F8` não contornável em backend real.
- **Assistente guiado de calibração (`R0.1.0-I`):** `GuidedCalibrationWizard` integrado à aba **Calibração visual** para guiar o usuário pelos elementos pendentes em PT-BR.
- **Replay visual offline e histórico de sessões (`R0.1.0-K`, `R0.1.0-O`):** `OfflineReplayRunner` sem entrada real e `SessionHistoryStore` atômico em `DATA_ROOT/metadata/automation_sessions.json`.
- **Empacotamento Windows (`R0.1.0-H`, `R0.1.0-X`):** Spec reproduzível em `packaging/isekai_bot.spec` e script `scripts/build-exe.ps1` com PyInstaller.

## Novidades da R0.1.0-D.2
- **Fluxo autônomo completo em execução única:** Abre o menu Auto, seleciona a raridade desejada, abre o seletor de martelos (`forge.hammer_selector` + `forge.hammer_options_region`), identifica e evita opções bloqueadas (`HammerDropdownAnalyzer`), seleciona a maior quantidade disponível (ou quantidade personalizada) e inicia a forja sem etapas manuais intermediárias quando calibrado.
- **Segurança `F8` e sincronização automática:** Registro efetivo da tecla `F8` obrigatório para execução real; pressionar `F8` revoga automaticamente a autorização real e atualiza todos os controles, com rearme manual via **Rearmar segurança**.
- **Correção `NO_RESOURCES` vs. Equipamentos:** Comparação/obtenção de equipamentos tem prioridade sobre `state.no_resources`.
- **Experiência em PT-BR:** Aba **Automação** simplificada com botão **Detectar jogo**, configurações avançadas recolhíveis e motivo explícito de bloqueio próximo a **Iniciar forja**.

## Novidades da R0.1.0-D / D.1
- **Aba Automação:** Controles para **Testar abertura do Auto**, **Simular fluxo completo**, **Executar forja uma vez**, **Pausar**, **Retomar**, **Parar** e **Parada de Emergência (`F8`)**.
- **Executor e Guardas (`automation/` e `safety/`):** Separação entre `SimulatedInputBackend` e `WindowsInputBackend` (`SendInput`, desabilitado por padrão), `ClickValidator` com 16 verificações pré-clique (incluindo primeiro plano, sobreposição via `WindowFromPoint` e frescor do frame), máquina de estados `ForgeWorkflowEngine` e prontidão progressiva (`assess_forge_readiness`).
- **Documentação:** Consulte [docs/AUTOMATION.md](docs/AUTOMATION.md).

## Novidades da R0.1.0-C (Homologada com ressalvas)
- **Aba Reconhecimento visual (Dry-Run):** Interpretação local de templates (`TM_CCOEFF_NORMED`), análise HSV/forma das setas de comparação (`UPGRADE` / `DOWNGRADE`), detecção do estado da tela (`GameStateDetector`), propostas de ação em modo simulação (`DecisionEngine`), overlay não destrutivo (`DetectionOverlay`) e monitoramento contínuo limitado.
- **Correções residuais da R0.1.0-B.2:** Remoção da sobreposição do `ToastManager` sobre o `LogPanel` recolhido, inclusão de `src/isekai_bot/review/` no ZIP de auditoria, remapeamento v2 na importação sem colisão, identidade canônica de imagens e rollback em `update_existing_reference`.
- **Documentação:** Consulte [docs/RECOGNITION.md](docs/RECOGNITION.md).

## Novidades da R0.1.0-B
- **Aba Calibração visual:** Canvas interativo com zoom/pan, seleção e redimensionamento não destrutivo de ROIs por mouse ou edição numérica, e prévia do recorte em tempo real.
- **Catálogo semântico e perfis:** Identificadores estáveis (`forge.*`, `rarity.*`, `equipment.*`, `state.*`), perfis persistentes com validação de compatibilidade (`COMPATIBLE`, `REVIEW_REQUIRED`, `INCOMPATIBLE`, `UNKNOWN`), múltiplas amostras PNG sem perdas (positivas, negativas, ausentes, desconhecidas) e exportação/importação segura de perfis ZIP.
- **Documentação:** Consulte [docs/CALIBRATION.md](docs/CALIBRATION.md).

## Novidades da R0.1.0-A.1 / A.2 (Homologadas)
- **Identificação canônica do jogo:** Prioridade ao executável `IsekaiWaifuOverlord.exe` (case-insensitive) e títulos compatíveis, eliminando falsos positivos com navegadores (`chrome.exe`), Steam ou IDEs.
- **Identidade composta e sessões:** Validação contínua de `HWND`, `PID`, nome do processo, caminho do executável, classe da janela, horário de criação do processo (`GetProcessTimes`) e `session_id` / geração de sessão.
- **Diretório de dados configurável:** Seleção nativa pela interface com validação rigorosa de segurança (rejeita raiz de unidade, diretórios do sistema, Steam, jogo, repositório, symlinks e junctions), criando `captures/`, `protected/`, `logs/`, `review/`, `temp/` e `metadata/`.
- **Gerenciamento de armazenamento e retenção FIFO:** `CaptureStorageManager` com limites configuráveis de quantidade, megabytes e reserva mínima livre em disco, além de proteção de capturas importantes.
- **Auditoria automatizada:** Script `.\scripts\export-review.ps1` e aba **Auditoria** na UI para gerar pacote ZIP sanitizado e validado com `MANIFEST.json`, `SOURCE_MAP.md`, `SOURCE_BUNDLE.txt` e evidências Git/testes.

## Instalação, Execução e Diagnóstico
```powershell
.\scripts\setup.ps1
.\scripts\doctor.ps1
.\scripts\run.ps1
```
Interpretador recomendado no workspace: `.venv\Scripts\python.exe` (configurado em `.vscode/settings.json`).

## Verificações e Exportação de Auditoria
```powershell
.\scripts\check.ps1
.\scripts\export-review.ps1 -Release "R0.1.0-A.1" -RunChecks
```

## Escopo e Limitações Conhecidas
- Apenas o modo **Diagnóstico** está ativo; nenhuma automação de cliques ou teclado está implementada.
- O backend `mss` captura pixels visíveis da tela (sujeito a sobreposição de janelas) e não captura janelas minimizadas.
- Consulte [docs/ROADMAP.md](docs/ROADMAP.md), [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) e [docs/VALIDATION.md](docs/VALIDATION.md).
