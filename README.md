# Isekai Overlord Bot

Aplicação desktop independente para diagnóstico visual, gerenciamento seguro de capturas e futura automação configurável do jogo **Isekai: Waifu Overlord** (Steam) no Windows 11.

> **Versão atual:** `R0.1.0-Z.9 — Release Candidate 10` (pacote `0.1.0rc10`) — **Reconhecimento Visual Adaptativo e Automação Unificada**

Consulte o [Guia Rápido do Usuário](docs/USER_GUIDE.md) para configuração passo a passo.

## Novidades da R0.1.0-Z.9 (`0.1.0rc10`)
- **Z9-01 (`TemplateMatcher`, `RecognitionService`):** Busca hierárquica em 4 níveis (região esperada → região expandida → contexto visual → multiescala limitada `[0.95, 1.05]`), tratando a ROI calibrada como referência inicial e clicando na posição atual detectada (nunca em candidatos ambíguos).
- **Z9-02 (`TemplateMatcher`, `RecognitionService`):** Reconhecimento estrutural do `forge.rarity_selector` com máscara de miolo variável (`match_gray_border_masked`), identificando o seletor independentemente de exibir Lendário, Mítico ou Sagrado.
- **Z9-03 & Z9-07 (`GameStateDetector`):** Reconhecimento hierárquico da comparação com altura dinâmica (`equipment.sell_button` / `equipment.equip_button` em qualquer altura dentro do painel) e classificação multi-evidência para `AUTO_FORGE_MENU` e `EQUIPMENT_COMPARISON`.
- **Z9-04 (`ForgeWorkflowEngine`, `AutomationController`):** Espera passiva `WAITING_FOR_GAME_FOCUS` com prazo de até `30s`, cancelamento por `F8` e estabilização após retorno do foco.
- **Z9-05 (`AutomationPanel`):** Fluxo unificado em 3 modalidades claras (**Preparar (sem consumir)**, **Iniciar forja**, **Ciclo contínuo**), movendo **Testar abertura do Auto** para diagnóstico opcional na área avançada.
- **Z9-06 (`DiagnosticsController`, `MainWindow`, `DetectionOverlay`):** Corrigido erro de `connected_identity` na prévia via `capture_preview_result()`, implementado `DetectionOverlay.render_frame()` e distinção visual entre região calibrada e região detectada.

## Novidades da R0.1.0-Z.8 (`0.1.0rc9`)
- **Consolidação e Bootstrap Único (`scripts/run.ps1`, `scripts/common.ps1`):** `.\scripts\run.ps1` prepara automaticamente o `.venv` (Python 3.12 64 bits), repara ambientes incompletos, detecta alterações de dependências por fingerprint SHA-256 e inicializa o bot sem exigir `setup.ps1` separado.
- **Z8-01 (`GuidedCalibrationView`):** Corrigido o callback **Testar reconhecimento** (`frame_bgr`, `profile`, `element_id` nomeados e `RecognitionStatus.DETECTED`).
- **Z8-02 (`MainWindow`, `AutomationPanel`):** Corrigida a prévia operacional (`detect_state` com argumentos nomeados e `selected_rarity_element_id`, captura de contexto na thread principal, propagação/log de erros e descarte após troca de raridade/desativação).
- **Z8-03 (`RecognitionService`, `GameStateDetector`):** Busca contextual de raridades diferenciando **lista aberta** (`forge.rarity_options_region`) e **seletor fechado** (`forge.rarity_selector`), tolerando mudança de posição após seleção.
- **Z8-04 (`HammerDropdownAnalyzer`):** Rejeição estrita de leituras numéricas parciais (`100` nunca vira `10`) e separação entre `availability_confidence` e `quantity_confidence`.
- **Z8-05 e Preparação sem Consumo (`ForgeWorkflowEngine`, `AutomationPanel`):** Opção **Preparar (sem consumir)** usando o mesmo motor operacional (`dry_prepare_only=True`), encerrando antes de clicar em **Iniciar**.

## Uso Rápido (Ponto de Entrada Único)
1. Clonar o repositório e acessar a branch `dev`:
   ```powershell
   git clone https://github.com/NatanXT/isekai-overlord-bot.git
   cd isekai-overlord-bot
   git checkout dev
   ```
2. Executar o bot com um único comando:
   ```powershell
   .\scripts\run.ps1
   ```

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

## Pré-requisitos do Windows
- Windows 10/11 (64 bits).
- Git para Windows.
- PowerShell 5.1 ou superior (nativo no Windows).
- Acesso à internet na primeira execução para download das dependências do PyPI.

## Versão Compatível do Python
- **Python 3.12 (64 bits)** (`>=3.12,<3.13`), com `pip`, `venv` e `Tkinter` habilitados.
- Caso o Python 3.12 (64 bits) não esteja instalado, baixe o instalador oficial em:
  https://www.python.org/downloads/release/python-31210/
  (marque **Add python.exe to PATH** e o **Python Launcher (`py`)** durante a instalação).

## Primeira Execução
Ao executar `.\scripts\run.ps1` pela primeira vez em um computador recém-clonado:
- O script identifica a raiz do projeto automaticamente (independentemente do diretório atual do terminal).
- Localiza o Python 3.12 (64 bits), cria o ambiente virtual `.venv`, prepara o `pip` e instala o projeto com todas as dependências (`requirements.lock` + `pyproject.toml`).
- Valida as importações (incluindo `Tkinter`) e inicia a aplicação automaticamente.

## Execuções Posteriores
Nas execuções seguintes, `.\scripts\run.ps1` verifica rapidamente a saúde do `.venv` e o fingerprint das dependências (`.venv\.deps_fingerprint`):
- Se o ambiente estiver íntegro e inalterado, inicia o bot diretamente sem reinstalar pacotes e sem acessar a internet.
- Se `.venv` estiver incompleto, repara apenas o necessário.

## Instalação Manual Opcional
Para preparar ou atualizar o ambiente manualmente sem abrir a interface:
```powershell
.\scripts\setup.ps1
```

## Diagnóstico e Verificações
- Diagnóstico completo do ambiente, Python, módulos e diretório de dados:
  ```powershell
  .\scripts\doctor.ps1
  ```
- Verificações de qualidade (`ruff check`, `ruff format --check`, `pytest --cov=isekai_bot`, `pip check`):
  ```powershell
  .\scripts\check.ps1
  ```
- Exportação de pacote de auditoria:
  ```powershell
  .\scripts\export-review.ps1 -Release "R0.1.0-A.3" -RunChecks
  ```

## Atualização de Dependências
Após um `git pull` que altere `pyproject.toml` ou `requirements.lock`, o `.\scripts\run.ps1` detecta a mudança pelo fingerprint SHA-256 e atualiza o ambiente automaticamente antes de iniciar o bot.

## Problemas Comuns
- **"Python 3.12 (64 bits) compatível não encontrado"**: instale o Python 3.12.10 (64 bits) no link oficial acima e certifique-se de que `py -3.12` ou `python` esteja acessível.
- **Falha de rede/PyPI durante a instalação**: verifique conexão/proxy corporativo; o erro detalhado é preservado no console e gravado no log de bootstrap.
- **Jogo não encontrado ao abrir o bot**: comportamento esperado quando o jogo está fechado; o bot inicia normalmente em modo de espera e não exige o jogo aberto para inicializar.

## Localização dos Logs e Dados Locais
- **Configuração bootstrap:** `%LOCALAPPDATA%\IsekaiOverlordBot\settings.json`
- **Dados locais padrão (quando não personalizado):** `%LOCALAPPDATA%\IsekaiOverlordBot\` (`captures/`, `protected/`, `logs/`, `review/`, `temp/`, `metadata/`)
- **Logs da aplicação:** `<data_root>\logs\isekai_bot.log`
- **Log de preparação/bootstrap:** `%LOCALAPPDATA%\IsekaiOverlordBot\logs\bootstrap.log`

## Importação de Perfis de Outro Computador
- Utilize a exportação/importação de perfis ZIP diretamente na aba **Calibração visual** para transferir perfis calibrados entre computadores sem enviar dados locais ao Git.
- Para reaproveitar preferências gerais, copie o arquivo `settings.json` para `%LOCALAPPDATA%\IsekaiOverlordBot\settings.json` (caso o campo `storage.data_root` aponte para um caminho inexistente no novo computador, o bot faz fallback seguro para o diretório padrão local sem quebrar a inicialização).

## Escopo e Limitações Conhecidas
- A automação real de forja depende de calibração prévia no perfil ativo, autorização explícita e tecla de emergência `F8` registrada.
- O backend `PrintWindow` reduz a sensibilidade à sobreposição de janelas; quando o fallback `mss` é usado, a captura exige visibilidade da janela e não funciona com a janela minimizada.
- Consulte [docs/ROADMAP.md](docs/ROADMAP.md), [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md), [docs/VALIDATION.md](docs/VALIDATION.md) e [docs/KNOWN_LIMITATIONS.md](docs/KNOWN_LIMITATIONS.md).
