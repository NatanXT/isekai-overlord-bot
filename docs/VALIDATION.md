# Validação — Isekai Overlord Bot (R0.1.0-A.1)

## 1. Roteiro de Validação Manual no Desktop Real
1. **Conexão:** Abrir o jogo pela Steam, abrir o bot (`.\scripts\run.ps1`), clicar em **Detectar jogo**, confirmar seleção de `IsekaiWaifuOverlord.exe` (e que Chrome/Steam não são candidatos), clicar em **Conectar** e conferir diagnóstico.
2. **Captura:** Manter o jogo visível, clicar em **Capturar tela**, conferir prévia e clicar em **Salvar captura**.
3. **Armazenamento:** Selecionar pasta de teste dedicada na aba **Armazenamento**, confirmar criação dos subdiretórios, ajustar limite para 3 capturas, salvar 4 capturas de teste, confirmar retenção FIFO, proteger 1 captura, criar arquivo externo de teste e confirmar preservação de ambos.
4. **Persistência:** Fechar e reabrir o bot, confirmando persistência do diretório, limites e proteções.
5. **Sessão e geometria:** Desconectar (confirmar invalidação da captura), reconectar, mover/redimensionar/minimizar/restaurar e fechar o jogo (confirmando `WINDOW_UNAVAILABLE`).
6. **Auditoria:** Na aba **Auditoria** (ou via `.\scripts\export-review.ps1`), gerar pacote ZIP, abrir pasta e conferir versão/nome.
