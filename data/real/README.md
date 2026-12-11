# Dados reais do MotionLab

`motionlab_real.csv` reúne as sessões gravadas com a ESP32 (HC-SR04 e TCRT5000) pela coleta guiada da interface (Motion Intelligence → Sinais ao vivo → Coleta guiada), em 02 e 03/12/2026. É a coorte usada no treino com dados reais, no comparativo simulado × real × misto e no teste de estresse.

| | |
|---|---|
| Leituras | 18.505 |
| Participantes | 6 (`p01` a `p06`), pseudônimos; nenhum nome ou dado pessoal no arquivo |
| Sessões | 8 (p02 e p06 gravaram duas) |
| Período de amostragem | 70 ms |
| Origem | `real_hardware` |
| SHA-256 do conteúdo | `666295adff018a933ef8a8c9a0f95bf0ab0e21e2b0c2ae7d077f34a4bedae669` |

O hash é o de `ml.experiment.dataset_digest`, calculado sobre os registros. As pessoas participaram voluntariamente, sabendo que as leituras do sensor seriam usadas no projeto. A correspondência entre códigos e pessoas fica fora do repositório.

## Protocolo de coleta

Cada repetição tem sete etapas, sempre com um tempo de preparo (não gravado) antes da captura: repouso (10 s), aproximar (2 s), repouso (10 s), afastar (2 s), repouso (10 s), segurar a mão parada a ~15 cm (10 s) e repouso (10 s). Cada captura recebe um número de trecho (`capture_segment`): o pré-processamento recomeça o filtro em cada trecho e nenhuma janela atravessa dois trechos. O protocolo pede o sensor livre até 80 cm.

O fundo visto pelo sensor no repouso (mediana das leituras de repouso) mudou de pessoa para pessoa, porque a bancada foi montada em lugares diferentes: p01 193 cm, p02 68 cm, p03 91 cm, p04 58 cm, p05 31 cm e p06 79 cm.

**Critério da bancada.** Os gestos acontecem até 45 cm do sensor (a zona ativa): esse é o limite operacional, e um objeto parado mais perto que isso é lido como mão. Os 80 cm do protocolo são uma recomendação, para deixar margem. p02, p04 e p06 ficaram abaixo da recomendação, mas com o fundo fora da zona ativa, e foram mantidas; a p05, com o fundo a 31 cm, dentro da zona, saiu da coorte e virou o teste de estresse.

## Exclusões (`exclusions.json`)

Os arquivos não são editados; o que sai da análise está listado com o motivo e vai para o manifesto de cada experimento.

| O quê | Motivo |
|---|---|
| p02, sessão de 03/12, trechos 6 e 7 | a pessoa segurou a mão no tempo do repouso (trechos trocados) |
| p04, trechos 16 e 18 | a mão saiu do cone do sensor no meio do gesto; o resto do trecho é só o fundo |
| p05, participante inteira | gravada com um objeto parado a ~31 cm, dentro da zona ativa: o repouso dela parece uma mão parada. Fica fora da coorte e é usada à parte como **teste de estresse** |

## Como reproduzir

O [guia do experimento real](../../reports/experimento_real/README.md#como-reproduzir) mantém os comandos de treino, robustez e calibração. Para reproduzir a Tabela 7 com o manifesto de referência, execute na raiz:

```sh
mkdir -p data/experiments
python -m ml.sim2real --real-dir data/real --synthetic-dir data/bootstrap --training-from reports/experimento_real/manifest.json --tune compact --workers 4 --output data/experiments/sim2real.json
```

A opção `--tune compact` refaz a busca de hiperparâmetros dentro de cada rodada, com a pessoa de teste reservada. O [notebook 03](../../notebooks/03_dados_reais.ipynb) reúne a análise exploratória e os resultados.
