# Guia Rápido do Usuário — Isekai Overlord Bot (`R0.1.0-Z — Release Candidate 1`)

Este guia descreve como configurar e utilizar o **Isekai Overlord Bot** no Windows 11 com segurança.

---

## 1. Pré-requisitos

- **Sistema operacional:** Windows 11 (64 bits).
- **Jogo:** *Isekai: Waifu Overlord* (Steam), aberto em modo janela ou janela sem bordas.
- **Execução:** Utilize `.\scripts\run.ps1` ou `.venv\Scripts\python.exe -m isekai_bot`.
- **Conformidade:** Utilize a automação apenas após confirmar compatibilidade com os termos de uso do jogo. Em caso de dúvida, opere exclusivamente no **modo simulação** ou **Somente observar**.

---

## 2. Fluxo Passo a Passo

### Passo 1 — Conectar ao jogo (`Diagnóstico`)
1. Abra o jogo *Isekai: Waifu Overlord* pela Steam.
2. Na aba **Diagnóstico**, clique em **Detectar jogo** (ou use o atalho na aba Automação) e clique em **Conectar**.
3. Confirme que a janela `IsekaiWaifuOverlord.exe` aparece conectada com geometria e DPI válidos.

### Passo 2 — Calibrar referências visuais (`Calibração visual`)
1. Selecione ou crie um **Perfil** compatível com a resolução atual da janela do jogo.
2. Clique em **Capturar do jogo** (ou abra uma captura histórica).
3. Use o **Assistente guiado** para avançar elemento por elemento com instruções em português:
   - **Forja:** `forge.auto_button`, `forge.auto_dialog`, `forge.rarity_selector`, `forge.rarity_options_region`, `forge.hammer_selector`, `forge.hammer_options_region`, `forge.start_button`.
   - **Raridades:** `rarity.legendary`, `rarity.mythic`, `rarity.sacred`.
   - **Equipamentos:** `equipment.result_item`, `equipment.comparison_dialog`, `equipment.comparison_indicator_region`, `equipment.indicator_up`, `equipment.indicator_down`, `equipment.equip_button`, `equipment.sell_button`.
4. Para cada elemento, desenhe a ROI no canvas e clique em **Salvar nova amostra**.

### Passo 3 — Validar offline (`Reconhecimento visual`)
1. Antes de habilitar qualquer clique real, abra a aba **Reconhecimento visual**.
2. Carregue uma captura ou ative o monitoramento somente leitura.
3. Confirme que o estado da tela, a raridade, os martelos e a seta de comparação são identificados sem ambiguidade.

### Passo 4 — Operar a automação (`Automação`)
1. Escolha a **Raridade desejada** e a **Estratégia de martelos** (`Máximo disponível` ou `Quantidade personalizada`).
2. Escolha a **Política de equipamentos**:
   - `Somente observar` (padrão mais seguro);
   - `Recomendar ação` (pausa e exibe recomendação);
   - `Equipar automaticamente` / `Vender automaticamente` / `Gerenciamento completo` (exigem caixas de autorização explícitas).
3. Teste primeiro com **Simular fluxo** (nenhum clique real).
4. Para execução real:
   - Confirme que a tecla global de emergência **F8** está ativa no banner superior;
   - Marque **Autorizo cliques reais nesta sessão (termos do jogo)** e, se desejar ciclo contínuo, marque as autorizações explícitas de equipar/vender;
   - Clique em **Iniciar forja** (execução única) ou **Ciclo contínuo**, confirme no diálogo e **retorne o foco à janela do jogo** (o bot aguarda passivamente sem roubar foco).

---

## 3. Segurança e Parada de Emergência (`F8`)

- **Tecla global `F8`:** Interrompe imediatamente qualquer ação do bot, mesmo quando o jogo está em primeiro plano.
- **Rearme manual:** Após `F8`, nenhuma ação volta automaticamente; clique em **Rearmar segurança** na aba Automação quando desejar operar novamente.
- **Observação:** `F8` interrompe os cliques do bot, mas não cancela uma forja já iniciada internamente pelo servidor/cliente do jogo.
- **Fallback conservador:** Diante de qualquer ambiguidade (seta incerta, janela obstruída/minimizada, divergência de sessão ou DPI), o bot **pausa** automaticamente sem clicar.
