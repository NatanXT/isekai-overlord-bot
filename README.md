# Isekai Overlord Bot

Aplicação desktop independente para diagnóstico visual, gerenciamento seguro de capturas e futura automação configurável do jogo **Isekai: Waifu Overlord** (Steam) no Windows 11.

> **Versão atual:** `R0.1.0-A.1` (pacote `0.1.0a2`) — **Modo Diagnóstico (Hardening)**

## Novidades da R0.1.0-A.1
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
