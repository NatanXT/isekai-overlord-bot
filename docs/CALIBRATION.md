# Laboratório de Calibração Visual — Isekai Overlord Bot (R0.1.0-B)

## 1. Conceito de ROI e Convenção de Coordenadas
- Toda **Região de Interesse (ROI)** usa intervalos semiabertos `[x, x + width)` e `[y, y + height)` em pixels físicos relativos à **área cliente** da janela do jogo (origem `(0, 0)` no canto superior esquerdo da área útil, sem bordas ou barra de título).
- Cada ROI armazena simultaneamente coordenadas absolutas em pixels (`x, y, width, height`) e coordenadas normalizadas (`[0..1]`) em relação à resolução de referência (`reference_width x reference_height`).

## 2. Transformações Geométricas (`ViewportTransform`)
- O canvas interativo exibe a imagem mantendo a proporção original (letterboxing), com suporte a zoom (`0.2x` a `8.0x`) e pan (botão direito).
- As marcações e alças de redimensionamento são desenhadas como overlay não destrutivo no `tk.Canvas`.
- O recorte de templates (`crop_bgr_region`) lê diretamente a matriz BGR original em resolução integral, preservando 100% dos pixels originais independentemente do zoom ou tamanho da janela.

## 3. Catálogo Semântico e Múltiplas Amostras
- Elementos usam identificadores estáveis independentes de idioma (ex.: `forge.auto_button`, `rarity.legendary`, `equipment.indicator_up`, `equipment.indicator_down`, `state.loading`).
- É possível cadastrar novos elementos observados (ex.: novas raridades) sem alterar a arquitetura central.
- Cada elemento suporta múltiplas amostras PNG sem perdas com polaridade explícita (`POSITIVE`, `NEGATIVE`, `ABSENT`, `UNKNOWN`) — essencial para diferenciar a seta verde para cima, seta vermelha para baixo e ausência de indicador na etapa C.

## 4. Perfis, Referências Independentes (v2), Compatibilidade e Armazenamento
- Perfis (`schema_version=2`) separam `elements` (região de busca operacional) de `references` (`ElementReference` por amostra: `reference_id`, `roi_id`, `template_id`, `source_image_id`, `x, y, width, height`, `template_sha256`, `needs_review`).
- Perfis `schema_version=1` são migrados automaticamente com backup `.v1.*.bak.json`; amostras ambíguas preservam o PNG com `needs_review=True` sem inventar coordenadas.
- Perfis são salvos em `DATA_ROOT/calibration/profiles/<profile_id>.json` e templates em `DATA_ROOT/calibration/templates/<profile_id>/<element_id>/`.
- Dados de calibração **não participam** da retenção FIFO de capturas temporárias.
- `validate_profile_compatibility()` classifica perfis em `COMPATIBLE`, `REVIEW_REQUIRED`, `INCOMPATIBLE` ou `UNKNOWN` considerando executável, resolução, proporção e DPI. Coordenadas normalizadas podem ser projetadas para revisão manual, sem validação automática.

## 5. Importação, Exportação e Preparação para a Etapa C
- Perfis e templates podem ser exportados/importados em pacotes ZIP independentes com `MANIFEST.json` e verificação SHA-256.
- A etapa **R0.1.0-B** prepara exclusivamente as referências visuais; nenhum classificador definitivo ou clique automático está ativo.
