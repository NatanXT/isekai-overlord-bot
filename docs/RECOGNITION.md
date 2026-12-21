# Motor de Reconhecimento Visual (`R0.1.0-C`)

Documentação técnica da arquitetura de reconhecimento visual e decisão simulada (*dry-run*) do **Isekai Overlord Bot**.

## 1. Visão Geral

O módulo `src/isekai_bot/vision/recognition/` consome as referências calibradas do modelo v2 (`ElementReference`, `VisualTemplate` e `CalibrationProfile`) para:

1. **Avaliar prontidão do perfil** (`inspect_profile_readiness`): identifica quantos elementos obrigatórios do fluxo MVP possuem amostras positivas habilitadas e revisadas.
2. **Reconhecer elementos da interface** (`RecognitionService` + `TemplateMatcher` + `TemplateCache`): executa correspondência local por templates (`cv2.TM_CCOEFF_NORMED`) sem GPU, serviços externos ou modificação do jogo.
3. **Analisar indicador de comparação** (`ColorAnalyzer`): combina análise de cor em HSV (verde vs. vermelho), geometria vertical da máscara (seta ascendente vs. descendente) e evidências de template (`equipment.indicator_up` / `equipment.indicator_down`).
4. **Interpretar o estado da tela** (`GameStateDetector`): consolida as detecções em um `GameStateSnapshot` (`FORGE_IDLE`, `AUTO_FORGE_MENU`, `EQUIPMENT_FOUND`, `EQUIPMENT_COMPARISON`, `NO_RESOURCES`, `LOADING`, `CONFIRMATION_DIALOG`, `ERROR_DIALOG`, `INCOMPATIBLE_STATE` ou `UNKNOWN`).
5. **Propor próxima ação em modo simulação** (`DecisionEngine`): produz um `ProposedActionDecision` com `dry_run_only=True`, sem executar cliques ou teclas reais.

## 2. Contratos e Garantias de Segurança (Fail-Closed)

- **Pontuação não é probabilidade**: o valor `score` retornado por `TM_CCOEFF_NORMED` é uma similaridade normalizada de correlação cruzada (`[-1.0, 1.0]`), não uma probabilidade estatística de acerto.
- **Exclusão de referências inválidas**: amostras desabilitadas (`enabled=False`), marcadas com `needs_review=True`, com PNG ausente ou com SHA-256 divergente são rejeitadas automaticamente.
- **Amostras negativas**: referências com `polarity=SamplePolarity.NEGATIVE` nunca autorizam detecções; servem como contraste para sinalizar `AMBIGUOUS` quando competem com a amostra positiva.
- **Proteção contra templates uniformes**: templates com desvio-padrão em escala de cinza inferior a `2.0` são rejeitados para evitar falsos positivos em áreas lisas.
- **Compatibilidade de resolução**: divergências entre a resolução do frame e `profile.client_width x profile.client_height` retornam `INCOMPATIBLE` / `INCOMPATIBLE_STATE` na detecção operacional, sem redimensionar templates arbitrariamente.
- **Modo simulação obrigatório**: toda decisão retornada por `DecisionEngine.decide()` possui `dry_run_only=True`.

## 3. Interface e Monitoramento Contínuo

A aba **Reconhecimento visual** exibe:
- Banner permanente indicando **MODO SIMULAÇÃO (DRY-RUN)**.
- Prévia não destrutiva (`DetectionOverlay`) com caixas de busca (azul), detecções aceitas (verde), ambíguas (âmbar), região do indicador (amarelo) e alvo da ação proposta (roxo).
- Controles manuais para análise pontual (*Analisar captura atual* e *Analisar imagem...*) e monitoramento contínuo limitado (*Iniciar/Parar monitoramento* com intervalo mínimo de `500 ms`, padrão `1000 ms`, jamais iniciado automaticamente).
- Cancelamento automático ao desconectar o jogo, invalidar sessão ou fechar a janela.
