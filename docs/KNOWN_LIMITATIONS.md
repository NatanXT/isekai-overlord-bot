# Limitações Conhecidas — R0.1.0-Z.9 (`0.1.0rc10`)

1. **Validação manual no jogo real pendente (Z.9):**
   - A abertura real do menu Auto foi aprovada na R0.1.0-Z.4; o fluxo unificado com busca adaptativa (`Z9-01`..`Z9-07`), espera de foco de até `30s` e comparação em altura variável ainda aguarda validação assistida no jogo real. Todos os testes automatizados usam `SimulatedInputBackend` ou stubs seguros (validação lógica, não homologação real).
2. **Backends de captura (`PrintWindow` vs. `MSS` vs. `WGC`):**
   - `Win32PrintWindowBackend` (`PW_RENDERFULLCONTENT`) reduz a dependência de sobreposição de janelas em aplicativos desktop convencionais, mas janelas em modo exclusivo ou com aceleração específica podem retornar frame preto; nesses casos o sistema alterna automaticamente para `MssScreenBackend`, o qual ainda requer a área cliente visível no monitor. `Windows.Graphics.Capture` (WGC) não foi implementado nesta versão.
3. **Leitura numérica local de martelos (`extract_quantity`):**
   - Utiliza correspondência local de dígitos OpenCV sem dependências externas; fontes estilizadas incomuns no jogo real podem exigir calibração explícita de `forge.hammer_option_<N>` ou validação manual antes de iniciar.
4. **Empacotamento executável Windows (`PyInstaller`):**
   - `packaging/isekai_bot.spec` e `scripts/build-exe.ps1` estão incluídos e validados no pacote de revisão, porém a geração do `.exe` final permanece pendente de execução/validação em ambiente com `PyInstaller` instalado fora do sandbox.
5. **Parada de emergência `F8`:**
   - Interrompe imediatamente os cliques e o workflow do bot, mas não cancela uma forja já iniciada pelo cliente/servidor do jogo.
