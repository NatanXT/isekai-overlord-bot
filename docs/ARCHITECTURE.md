# Arquitetura — Isekai Overlord Bot (R0.1.0-A.1)

## 1. Visão Geral e Camadas
- **`core/`**: configurações (`schema_version=2` em `%LOCALAPPDATA%\IsekaiOverlordBot\settings.json` como bootstrap estável), validação segura de caminhos (`paths.py`), métricas de RAM do processo (`resources.py`), máquina de estados (`state.py`) e logging rotativo (`logger.py`).
- **`platform/windows/`**: identificação canônica (`IsekaiWaifuOverlord.exe` como critério primário, títulos normalizados como critério secundário, rejeição explícita de navegadores/Steam/IDEs/bot), `WindowIdentity` com `process_created_at` e `session_id`, e DPI `PerMonitorV2`.
- **`vision/`**: captura via `mss` (`screen_capture.py`) e `CaptureStorageManager` (`capture_storage.py`) com manifesto de propriedade, retenção FIFO, proteção de capturas e lock entre processos.
- **`review/`**: exportador estático/sanitizado de pacotes ZIP de auditoria (`exporter.py`) compartilhado entre CLI (`export-review.ps1`) e UI.
- **`safety/`**: `ExecutionGuard` fail-closed mantendo automação de entrada desativada.
- **`ui/`**: `MainWindow` com abas `Diagnóstico`, `Armazenamento` e `Auditoria`, e `DiagnosticsController` com `session_generation` para descarte de resultados obsoletos.

## 2. Estrutura do Diretório de Dados (`DATA_ROOT`)
```text
DATA_ROOT/
├── captures/      # Capturas temporárias gerenciadas (elegíveis para FIFO)
├── protected/     # Capturas protegidas (nunca removidas automaticamente)
├── logs/          # Logs rotativos
├── review/        # Pacotes ZIP de auditoria
├── temp/          # Arquivos temporários do bot
└── metadata/      # Manifesto (captures_manifest.json), lock e marcador de propriedade
```

## 3. Segurança, Memória e Concorrência
- Nenhuma exclusão usa `shutil.rmtree` ou atinge arquivos externos/desconhecidos; todos os caminhos são revalidados contra symlinks e junctions antes de escrever ou excluir.
- Apenas a captura ativa é mantida em memória na sessão; referências antigas são descartadas ao desconectar ou falhar.
- Alteração de `data_root` utiliza a **Opção A** (preserva integralmente o diretório anterior sem migração automática).
