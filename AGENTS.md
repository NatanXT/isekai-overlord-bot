# AGENTS.md — Isekai Overlord Bot

Contexto permanente para desenvolvimento assistido neste repositório.

## 1. Objetivo do Projeto
Aplicação desktop independente em Python para Windows 11 destinada à automação visual configurável do jogo **Isekai: Waifu Overlord** (Steam), utilizando exclusivamente captura de tela e reconhecimento visual, sem injeção de DLL, leitura/escrita de memória, modificação de arquivos do jogo ou interceptação de rede.

## 2. Repositório e Branches
- Repositório oficial: `https://github.com/NatanXT/isekai-overlord-bot`
- Branch de desenvolvimento: `dev` (toda implementação ocorre aqui).
- Branch estável: `main` (nunca modificar diretamente; apenas via revisão, validação e merge aprovado).
- **Proibido** executar `git commit`, `git push`, `git reset --hard`, `git clean` destrutivo ou merge em `main` sem autorização explícita.

## 3. Stack e Arquitetura
- **Python 3.12 (64-bit)** em `.venv/`.
- **Runtime**: `pywin32`, `mss`, `opencv-python-headless`, `numpy`, `pillow`, `customtkinter`, `platformdirs`.
- **Qualidade**: `pytest`, `pytest-cov`, `ruff`.
- **Dependências reproduzíveis**: `pyproject.toml` (fonte principal) + `requirements.lock` (constraints).
- **Arquitetura**: Monólito modular em `src/isekai_bot/`:
  - `core/`: configurações (`schema_version=2`), paths seguros, recursos/RAM, exceções, logging rotativo, máquina de estados.
  - `platform/windows/`: identificação canônica (`IsekaiWaifuOverlord.exe` + títulos), identidade composta (`HWND`, `PID`, `process_created_at`, `session_id`) e DPI `PerMonitorV2`.
  - `vision/`: captura da área cliente via MSS (`BGRA` -> `BGR` -> `RGB`) e `CaptureStorageManager` (retenção FIFO, proteção, manifesto).
  - `review/`: exportador automatizado de pacotes ZIP de auditoria (`export-review.ps1`).
  - `safety/`: guardas fail-closed (`ExecutionGuard`).
  - `automation/`: reservado para etapas futuras.
  - `ui/`: interface CustomTkinter em PT-BR com abas (`Diagnóstico`, `Armazenamento`, `Auditoria`), tokens de design e controller com geração de sessão.

## 4. Convenções
- Código-fonte, classes, métodos e variáveis em **inglês**; UTF-8; type hints nas interfaces públicas.
- Interface gráfica e documentação principal em **português do Brasil (PT-BR)**.
- A camada `ui/` não acessa APIs Win32 diretamente; a camada `vision/` não depende da `ui/`.
- Nunca reportar testes, versões ou capturas sem evidência real de execução.
- Preservar funcionalidades já aprovadas e não avançar para etapas futuras do roadmap sem aprovação explícita.

## 5. Protocolo de Entrega e Auditoria
A partir da `R0.1.0-A.1`, toda entrega técnica deverá seguir obrigatoriamente:
1. Identificar a branch (`dev`) e confirmar integridade do repositório.
2. Preservar alterações existentes.
3. Implementar o escopo solicitado.
4. Executar verificações aplicáveis (`ruff check`, `ruff format --check`, `pytest --cov=isekai_bot`, `pip check`).
5. Atualizar a documentação.
6. Elaborar relatório técnico completo.
7. Classificar critérios de aceite individualmente com evidências reais.
8. Executar `.\scripts\export-review.ps1 -Release "<VERSAO>" -RunChecks`.
9. Validar a integridade e os hashes do pacote ZIP gerado.
10. Informar o caminho completo do ZIP ao usuário.
11. Apresentar sugestão de título e descrição do commit (sem executar commit/push/merge).
12. Aguardar revisão técnica e validação manual quando aplicável.

## 6. Comandos Principais
- Setup: `.\scripts\setup.ps1`
- Execução: `.\scripts\run.ps1` (ou `.venv\Scripts\python.exe -m isekai_bot`)
- Diagnóstico: `.\scripts\doctor.ps1`
- Verificação completa: `.\scripts\check.ps1`
- Exportação de auditoria: `.\scripts\export-review.ps1 -Release "R0.1.0-A.1" -RunChecks`
