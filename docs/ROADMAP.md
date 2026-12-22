# Roadmap Oficial — Isekai Overlord Bot

As etapas **R0.1.0-A**, **R0.1.0-B** e **R0.1.0-C** foram homologadas. As etapas **R0.1.0-D.2** até **R0.1.0-Z.2 (`0.1.0rc3`)** estão implementadas, verificadas por suíte automatizada e aguardam validação manual assistida no jogo real.

| Etapa | Título | Situação |
| :--- | :--- | :--- |
| **R0.1.0-A** | Fundação arquitetural e identificação do jogo | Homologada (GO) |
| **R0.1.0-A.1** | Hardening arquitetural, identificação canônica, armazenamento e auditoria | Homologada (GO) |
| **R0.1.0-A.2** | Lapidação final da segurança de armazenamento (locks, SHA-256, colisões, rollback) | Homologada pelo usuário (10/10 validações manuais, GO) |
| **R0.1.0-B** | Captura, calibração e mapeamento visual | Concluída (GO CONDICIONAL — 21/24 cenários manuais aprovados) |
| **R0.1.0-B.1** | Lapidação funcional e integridade da calibração visual | Concluída (GO CONDICIONAL — 17/19 cenários manuais aprovados) |
| **R0.1.0-B.2** | Finalização da calibração, referências independentes e UI/UX responsiva | Homologada pelo usuário (GO com ressalvas tratadas na R0.1.0-C) |
| **R0.1.0-C** | Motor de reconhecimento visual e inteligência operacional (Dry-Run) | Homologada pelo usuário (com ressalvas tratadas na R0.1.0-D) |
| **R0.1.0-D** | Automação do menu Auto, raridade, martelos e início controlado | Concluída (revisada na R0.1.0-D.1) |
| **R0.1.0-D.1** | Correções operacionais (`WAITING_FOR_GAME_FOCUS`, `ClickValidator`) e liberação do 1º clique real | Concluída (evoluída para R0.1.0-D.2) |
| **R0.1.0-D.2** | Primeira forja autônoma, seletor de martelos e UX simplificada em PT-BR | Implementada (aguardando validação manual) |
| **R0.1.0-E .. H** | Gerenciamento de equipamentos, UI operacional definitiva, testes E2E e spec PyInstaller | Implementada (aguardando validação manual) |
| **R0.1.0-I .. P** | Assistente guiado, replay offline, ciclo contínuo e histórico atômico | Implementada (aguardando validação manual) |
| **R0.1.0-Q .. Z** | Estabilidade, segurança negativa, guia do usuário e RC1 | Implementada e auditada |
| **R0.1.0-Z.1** | Correções da auditoria RC1 (assistente, dígitos OpenCV, ciclo, pós-condições) | Implementada e auditada |
| **R0.1.0-Z.2** | Orçamento total de martelos, deduplicação entre telas, Replay Offline UI, sincronização do assistente e validações finais (`0.1.0rc3`) | Implementada e auditada |
| **R0.1.0-Z.3** | Estabilização final: validação estrita de limites, reserva de orçamento, restrição do legado e consistência em 2 capturas (`0.1.0rc4`) | Implementada e auditada |
| **R0.1.0-Z.4** | Desbloqueio operacional: promoção do teste Auto, prontidão objetiva, bloqueio definitivo do caminho legado e roteiro simplificado (`0.1.0rc5`) | Concluída (validação parcial do usuário aprovou abertura do Auto; pendências tratadas na Z.5) |
| **R0.1.0-Z.5** | Inteligência visual, conexão idempotente, `PrintWindow` com fallback `MSS`, raridade contextual, modal rolável, `StyledDropdown`, seletor de perfil e prévia ao vivo (`0.1.0rc6`) | Concluída (base da Z.6) |
| **R0.1.0-Z.6** | Calibração guiada em 12 etapas em PT-BR, fim do reset de elemento, catálogo amigável, reutilização de capturas, sugestão contextual e integração direta (`0.1.0rc7`) | Concluída (base da Z.7) |
| **R0.1.0-Z.7** | Simplificação radical (Automação como tela inicial, auto-conexão, 7 telas agrupadas, `Z7-01`..`Z7-05` e prévia em background) (`0.1.0rc8`) | Concluída (base da Z.8) |
| **R0.1.0-Z.8** | Consolidação de conflitos, bootstrap único (`run.ps1`), correções `Z8-01`..`Z8-05`, raridade contextual e preparação sem consumo (`0.1.0rc9`) | Concluída (base da Z.9) |
| **R0.1.0-Z.9** | Reconhecimento visual adaptativo (`Z9-01`..`Z9-03`), foco 30s (`Z9-04`), automação unificada (`Z9-05`), prévia corrigida (`Z9-06`) e estados (`Z9-07`) (`0.1.0rc10`) | **Implementada (pronta para homologação manual do MVP)** |
