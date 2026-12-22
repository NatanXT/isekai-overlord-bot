# Validação — Isekai Overlord Bot

## 1. Homologação da Etapa A (Reportada pelo Usuário)
- **R0.1.0-A.2:** Aprovada manualmente pelo usuário (**10/10 validações manuais aprovadas**).

## 2. Resultado da Validação Manual da R0.1.0-B (Reportada pelo Usuário)
- **24 cenários executados:** `21` aprovados, `3` com falha (`87,5%` de aprovação), parecer **GO CONDICIONAL**.
- **Falhas reportadas e causas raiz corrigidas na R0.1.0-B.1:**
  1. **Movimentação da imagem (Pan):** Ausência de ferramenta explícita `Mover imagem`, falta de `<ButtonRelease-3>` e ausência de clamp no viewport.
  2. **Edição numérica (`X, Y, L, A`):** Entradas sem bindings de atualização automática/debounce e sem validação de limites antes de atualizar o canvas.
  3. **Prévia do recorte parando após a 1ª imagem:** `_on_image_loaded()` não sincronizava/limpava a prévia na troca de imagem e `CTkLabel.configure(image=None)` retinha estado obsoleto; corrigido com `tk.Label` + `ImageTk.PhotoImage` e fonte única de verdade da ROI.

## 3. Resultado da Validação Manual da R0.1.0-B.1 (Reportada pelo Usuário)
- **19 cenários executados:** `17` aprovados, `1` com falha (sobrescrita de ROI entre imagens diferentes), `1` pendente (compatibilidade após alteração de resolução) — `89,5%` de aprovação.

## 4. Homologação da R0.1.0-B.2 (Reportada pelo Usuário)
- **R0.1.0-B.2:** Homologada pelo proprietário em 19/12/2026 com ressalvas residuais (sobreposição no `LogPanel` recolhido, remapeamento de `template_id` na importação sem colisão, identidade canônica de imagem, rollback em `update_existing_reference` e inclusão de `src/isekai_bot/review/` no ZIP), todas endereçadas na **R0.1.0-C**.

## 5. Homologação da R0.1.0-C e Validação da R0.1.0-D.2
- **R0.1.0-D.1:** Validação manual aprovou inicialização, 6 abas, detecção/conexão, compatibilidade e `F8`; pendências operacionais (seletor suspenso de martelos, sincronização do `F8`/prontidão, prioridade `NO_RESOURCES` e UX PT-BR) foram corrigidas na **R0.1.0-D.2**.
- **R0.1.0-D.2 (Pendente de validação manual no jogo):**
  1. Abrir o bot, conectar ao jogo na aba **Automação**, selecionar perfil compatível e calibrar os 7 elementos obrigatórios da forja (`Botão Auto`, `Janela Auto`, `Seletor de raridade`, `Lista de raridades`, `Seletor de martelos`, `Lista de martelos`, `Botão Iniciar` + raridade desejada).
  2. Escolher raridade (`Lendário`/`Mítico`/`Sagrado`) e estratégia (`Máximo disponível`), marcar autorização, clicar em **Iniciar forja**, confirmar e retornar ao jogo.
  3. Observar execução autônoma completa e testar interrupção via `F8` + **Rearmar segurança**.

## 6. Roteiro de Validação Manual da R0.1.0-C
1. **Painel de logs e toasts:** Recolher o painel de logs e confirmar ausência de retângulo escuro na extremidade direita; disparar um toast e confirmar exibição e remoção limpa.
2. **Reconhecimento visual (Imagem e Ao Vivo):** Selecionar perfil calibrado na aba **Calibração visual**, abrir **Reconhecimento visual**, testar **Analisar imagem...** e **Analisar captura atual**, conferindo `DetectionOverlay`, `GameScreenState`, `ArrowClassification` (`UPGRADE`/`DOWNGRADE`/`AMBIGUOUS`) e `ProposedActionDecision` (`dry_run_only=True`).
3. **Monitoramento contínuo:** Iniciar monitoramento em `1000 ms`, desconectar o jogo e confirmar parada automática.
4. **Auditoria:** Gerar pacote ZIP (`.\scripts\export-review.ps1 -Release "R0.1.0-C" -RunChecks`) e confirmar presença de `src/isekai_bot/review/exporter.py` dentro do pacote.

## 7. Roteiro de Homologação Simplificado — R0.1.0-Z.7 (`0.1.0rc8`)
1. **Teste 1 — Abertura Direta e Auto-Conexão:** Com o jogo aberto, executar `.\scripts\run.ps1`; confirmar que o bot abre direto na aba **Automação**, conecta automaticamente à janela única válida e carrega o último/único perfil compatível.
2. **Teste 2 — Calibração Rápida por 7 Telas:** Clicar em **Calibrar jogo** e confirmar as 7 telas agrupadas (*Tela principal*, *Menu Auto* com múltiplos elementos na mesma captura, *Lista de raridades*, *Lista de martelos*, *Equipamento encontrado*, *Equipamento melhor*, *Equipamento inferior*).
3. **Teste 3 — Forja Única e Ciclo Contínuo Supervisionado:** Escolher raridade, quantidade de martelos e limite total; autorizar em único modal, testar prévia ao vivo sem travar a UI e validar interrupção por `F8`.

## 8. Roteiro Anterior — R0.1.0-Z.6 (`0.1.0rc7`)
1. **Teste 1 — Conexão e Modo Guiado:** Abrir o bot (`.\scripts\run.ps1`), conectar ao jogo na aba **Automação**, abrir **Calibração visual** (que inicia no **Modo guiado**) e selecionar o perfil diretamente no seletor superior.
2. **Teste 2 — Captura, Sugestão e Preservação do Elemento:** Na Etapa 1 (**Botão Auto**), testar **Capturar jogo (F9)** e **Contagem (3s)**; clicar em **Sugerir região**, ajustar se necessário, clicar em **Salvar referência** (confirmando que permanece na Etapa 1) e depois **Salvar e avançar** (Etapa 2). No **Laboratório avançado**, salvar 2 amostras consecutivas em `Janela Auto` e confirmar que a seleção não retorna para `Botão Auto`.
3. **Teste 3 — Reutilização de Captura e Progresso:** Na Etapa 3 (**Seletor de raridade**), clicar em **Reutilizar captura** da janela Auto, salvar e testar **Testar reconhecimento**. Pular a Etapa 8 (**Pular por enquanto**) e reiniciar o bot para confirmar que retoma da última etapa.
4. **Teste 4 — Integração Automação ↔ Calibração:** Na aba **Automação**, clicar em **Calibrar pendências** e confirmar que abre o **Modo guiado** já na etapa faltante.

## 8. Roteiro Anterior — R0.1.0-Z.5 (`0.1.0rc6`)
1. **Teste 1 — Conexão Idempotente:** Abrir o bot (`.\scripts\run.ps1`), conectar ao jogo na aba **Automação** via **Detectar / Conectar**, clicar novamente em **Detectar / Conectar** e confirmar que a sessão permanece conectada (sem desconexão forçada); testar **Desconectar** e reconectar.
2. **Teste 2 — Perfil e Prévia ao Vivo:** Selecionar o perfil `Isekai — Principal` direto na aba **Automação**, expandir **Visualização ao vivo do jogo** e clicar em **Atualizar prévia** (inclusive com sobreposição parcial para validar `PrintWindow` / fallback `MSS`).
3. **Teste 3 — Testar abertura do Auto:** Marcar a autorização e clicar em **Testar abertura do Auto** (já validado na Z.4; confirmar preservação).
4. **Teste 4 — Forja Única Supervisionada (Raridade + Martelos):** Escolher raridade, `Quantidade personalizada` reduzida e `Limite total de martelos` explícito, abrir **Iniciar forja** e validar que o seletor contextual e o polling concluem a seleção da raridade e disparam a forja.
5. **Teste 5 — Modal do Ciclo Contínuo e `F8`:** Clicar em **Ciclo contínuo** e confirmar que o modal exibe todo o texto com rolagem e os botões **Confirmar** / **Cancelar** visíveis e clicáveis; testar parada de emergência `F8` se iniciar ciclo limitado.

## 8. Roteiro Anterior — R0.1.0-Z.4 (`0.1.0rc5`)
1. **Teste 1 — Conexão e Perfil:** Abrir o bot (`.\scripts\run.ps1`), clicar em **Detectar jogo** na aba **Automação** e confirmar que o perfil `Isekai — Principal` está selecionado.
2. **Teste 2 — Testar abertura do Auto:** Caso `Testar abertura do Auto` indique pendência, clicar em **Calibrar pendências**, usar o **Assistente guiado** para `Botão Auto` / `Janela Auto`, voltar para **Automação**, marcar a autorização e clicar em **Testar abertura do Auto**.
3. **Teste 3 — Raridade e Martelos:** Calibrar `Seletor de martelos` e `Lista de martelos` (caso pendentes no perfil atual) e validar o reconhecimento da raridade e da quantidade na aba **Reconhecimento visual**.
4. **Teste 4 — Forja Única Supervisionada:** Selecionar `Quantidade personalizada` reduzida e `Limite total de martelos` explícito, manter venda/equipagem automática desmarcadas e clicar em **Iniciar forja**.
5. **Teste 5 — Recomendação de Equipamento:** Utilizar a política `Recomendar ação` para validar a leitura da seta verde/vermelha sem clicar automaticamente.
6. **Teste 6 — Ciclo Limitado:** Somente após aprovar os testes 1–5, testar `Ciclo contínuo` com `Máximo de ciclos` baixo e confirmar funcionamento do `F8`.

## 6. Roteiro Anterior (R0.1.0-B.2)
1. **Referências independentes:** Salvar amostra 01 na imagem A, abrir imagem B, salvar amostra 02 com outra ROI, retornar à imagem A e confirmar preservação de ambas as coordenadas e PNGs na galeria.
2. **Responsividade e logs:** Testar em janela compacta (`1040x700`), `1280x720` e maximizada; confirmar barra de salvamento sempre acessível, catálogo e logs recolhíveis, toasts e modais personalizados.
3. **Compatibilidade de resolução:** Alterar resolução do jogo e confirmar estado `Requer revisão`.
4. **Auditoria:** Gerar pacote ZIP (`.\scripts\export-review.ps1 -Release "R0.1.0-B.2" -RunChecks`).
1. **Movimentação:** Carregar imagem, aumentar zoom, selecionar `Mover imagem`, arrastar, voltar a `Selecionar ROI`, confirmar preservação da ROI e testar `Ajustar`.
2. **Coordenadas:** Criar ROI, editar `X`, `Y`, `L`, `A` e conferir atualização imediata do retângulo, alças e prévia (e erro em valor inválido).
3. **Prévia:** Carregar 1ª, 2ª e 3ª imagem selecionando regiões em cada uma, salvar template e conferir o PNG.
4. **Capturas:** Testar `Capturar nova imagem` direto na aba e `Abrir histórico` escolhendo item específico.
5. **Perfis:** Renomear, duplicar, arquivar, restaurar, excluir perfil descartável e testar confirmação de alterações não salvas.
6. **Importação e estabilidade:** Exportar perfil, importar como novo, alternar imagens sucessivamente e gerar ZIP de auditoria (`.\scripts\export-review.ps1 -Release "R0.1.0-B.1" -RunChecks`).
1. **Conexão:** Abrir o jogo pela Steam, abrir o bot (`.\scripts\run.ps1`), clicar em **Detectar jogo**, confirmar seleção de `IsekaiWaifuOverlord.exe` (e que Chrome/Steam não são candidatos), clicar em **Conectar** e conferir diagnóstico.
2. **Captura:** Manter o jogo visível, clicar em **Capturar tela**, conferir prévia e clicar em **Salvar captura**.
3. **Armazenamento:** Selecionar pasta de teste dedicada na aba **Armazenamento**, confirmar criação dos subdiretórios, ajustar limite para 3 capturas, salvar 4 capturas de teste, confirmar retenção FIFO, proteger 1 captura, criar arquivo externo de teste e confirmar preservação de ambos.
4. **Persistência:** Fechar e reabrir o bot, confirmando persistência do diretório, limites e proteções.
5. **Sessão e geometria:** Desconectar (confirmar invalidação da captura), reconectar, mover/redimensionar/minimizar/restaurar e fechar o jogo (confirmando `WINDOW_UNAVAILABLE`).
6. **Auditoria:** Na aba **Auditoria** (ou via `.\scripts\export-review.ps1`), gerar pacote ZIP, abrir pasta e conferir versão/nome.

## 9. Validação de Portabilidade e Inicialização Única (`R0.1.0-A.3` / `R0.1.0-Z.8`)
- **Inicialização única em clone limpo (sem `.venv`):** Executar `.\scripts\run.ps1`, confirmar criação automática do `.venv`, instalação das dependências e abertura da interface na aba **Automação** sem comandos extras.
- **Reutilização do ambiente:** Fechar e executar `.\scripts\run.ps1` novamente, confirmando abertura direta sem reinstalação.
- **Execução fora da raiz:** Executar `run.ps1` a partir de outro diretório e em caminho contendo espaços.

## 10. Evidências Automatizadas e Preparação Supervisionada (`R0.1.0-Z.8`)
- **Testes automatizados e de interface:** `.\scripts\check.ps1` (ruff, format, pytest, cobertura, pip check), `test_gui_smoke.py` (6 abas), `test_bootstrap_scripts.py` e `test_z8_regressions.py` (`Z8-01`..`Z8-05`).
- **Testes simulados (validação lógica, não homologação real):** `test_e2e_mvp_pipeline.py` e `test_z8_05_dry_prepare_only_stops_before_start_forge` validam `Auto → Raridade → Martelos` encerrando antes de `START_FORGE`.
- **Homologação real (pendente no jogo):** Executar **Preparar (sem consumir)** antes da primeira forja individual para validar abertura do Auto, seleção contextual de raridade e leitura numérica de martelos sem gasto.
