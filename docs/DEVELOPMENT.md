# Guia de Desenvolvimento — Isekai Overlord Bot

## 1. Ambiente e Dependências Reproduzíveis
- Interpretador recomendado: `.venv\Scripts\python.exe` (Python 3.12 64 bits, configurado em `.vscode/settings.json`).
- `pyproject.toml` é a fonte principal de metadados e dependências diretas; `requirements.lock` fixa as versões exatas (constraints) para Windows 11 / Python 3.12.
- Setup idempotente: `.\scripts\setup.ps1` (executa `pip install -c requirements.lock -e ".[dev]"`).
- Diagnóstico: `.\scripts\doctor.ps1`.

## 2. Verificações e Exportação de Auditoria
```powershell
.\scripts\check.ps1
.\scripts\export-review.ps1 -Release "R0.1.0-A.1" -RunChecks
```

## 3. Governança
- Toda implementação ocorre em `dev`; `main` permanece intocada até revisão e aprovação explícita.
- Siga o **Protocolo de Entrega e Auditoria** em `AGENTS.md`.
