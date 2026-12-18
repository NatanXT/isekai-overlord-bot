# Changelog

Todas as alterações notáveis deste projeto serão documentadas neste arquivo.

## [R0.1.0-A.2] — 2026-12-18

### Segurança e Hardening de Armazenamento
- Lock entre processos em `CaptureStorageManager` migrado para lock obrigatório de sistema operacional (`msvcrt.locking` no Windows / `fcntl.flock` em POSIX), liberado automaticamente pelo kernel em encerramento abrupto.
- Validação rigorosa do manifesto (rejeita path traversal, nomes inválidos, IDs/caminhos duplicados, hashes inválidos) e verificação de tamanho + SHA-256 imediatamente antes de excluir ou mover capturas.
- Tratamento seguro de colisões em `protect_capture()` e `unprotect_capture()` com nome alternativo único (`_alt_NN`) e rollback automático caso a gravação do manifesto falhe após mover o arquivo.
- `clean_stale_temp_files()` agora exige lock ativo, ausência em `_active_temp_files`, idade mínima (`300 s`) e assinatura PNG (ou arquivo vazio), preservando temporários externos.
- `CleanupResult` agora reporta `limits_satisfied` quando falhas/inconsistências impedem restabelecer limites FIFO.
- `DELIVERY_REPORT.md` gerado pelo exportador enriquecido com resumo técnico efetivo da entrega.

## [R0.1.0-A.1] — 2026-12-18

### Corrigido
- Falso positivo na detecção automática que selecionava o navegador `chrome.exe` pelo título; identificação agora exige processo canônico (`IsekaiWaifuOverlord.exe`).
- Descarte seguro de resultados assíncronos obsoletos e invalidação explícita de `_last_capture` ao desconectar, trocar de janela ou perder identidade.

### Adicionado
- `CaptureStorageManager` com manifesto de propriedade, retenção FIFO (quantidade, MB e reserva mínima livre), proteção de capturas (`protected/`) e limpeza manual com confirmação.
- Validação rigorosa de diretórios (`validate_data_root_path`) e seleção de diretório personalizado pela aba **Armazenamento**.
- Exportador automatizado de auditoria (`isekai_bot.review.exporter` e `scripts/export-review.ps1`) + aba **Auditoria** na UI.
- `requirements.lock` (constraints geradas do ambiente real) e `.vscode/settings.json`.
- Migração automática de configuração `schema_version` `1` -> `2` e diagnóstico real de RAM do processo (`Working Set`).
- Protocolo permanente de entrega e auditoria em `AGENTS.md`.

## [R0.1.0-A] — 2026-12-18
- Fundação arquitetural inicial, identificação Win32, DPI `PerMonitorV2`, captura MSS, UI escura CustomTkinter, configurações JSON, logging rotativo, scripts PowerShell e 39 testes automatizados.
