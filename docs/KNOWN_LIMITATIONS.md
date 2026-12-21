# Limitações Conhecidas — R0.1.0-Z.4 (`0.1.0rc5`)

1. **Validação manual no jogo real pendente (D.2 .. Z.4):**
   - Nenhuma ação real (`SendInput`) foi executada no jogo real durante o desenvolvimento desacompanhado; todos os fluxos operacionais foram validados com `SimulatedInputBackend` e capturas/cenários controlados.
2. **Leitura numérica local de martelos (`extract_quantity`):**
   - Utiliza correspondência local de dígitos OpenCV sem dependências externas; fontes estilizadas incomuns no jogo real podem exigir calibração explícita de `forge.hammer_option_<N>` ou validação manual antes de iniciar.
3. **Empacotamento executável Windows (`PyInstaller`):**
   - `packaging/isekai_bot.spec` e `scripts/build-exe.ps1` estão incluídos e validados no pacote de revisão, porém a geração do `.exe` final permanece pendente de execução/validação em ambiente com `PyInstaller` instalado fora do sandbox.
4. **Parada de emergência `F8`:**
   - Interrompe imediatamente os cliques e o workflow do bot, mas não cancela uma forja já iniciada pelo cliente/servidor do jogo.
