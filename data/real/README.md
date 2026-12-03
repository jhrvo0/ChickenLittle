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

O hash é o de `ml.experiment.dataset_digest`, calculado sobre os registros. As pessoas participaram voluntariamente, sabendo que as leituras do sensor seriam usadas no projeto; a correspondência entre códigos e pessoas não está no repositório.

## Protocolo de coleta

Cada repetição tem sete etapas, sempre com um tempo de preparo (não gravado) antes da captura: repouso (10 s), aproximar (2 s), repouso (10 s), afastar (2 s), repouso (10 s), segurar a mão parada a ~15 cm (10 s) e repouso (10 s). Cada captura recebe um número de trecho (`capture_segment`): o pré-processamento recomeça o filtro em cada trecho e nenhuma janela atravessa dois trechos. O protocolo pede o sensor livre até 80 cm.

O fundo visto pelo sensor no repouso mudou entre as sessões (68, 193, 91, 58, 31 e 80 cm, aproximadamente), porque a bancada foi montada em lugares diferentes.

## Exclusões (`exclusions.json`)

Os arquivos não são editados; o que sai da análise está listado com o motivo e vai para o manifesto de cada experimento.

| O quê | Motivo |
|---|---|
| p02, sessão de 03/12, trechos 6 e 7 | a pessoa segurou a mão no tempo do repouso (trechos trocados) |
| p04, trechos 16 e 18 | a mão saiu do cone do sensor no meio do gesto; o resto do trecho é só o fundo |
| p05, participante inteira | gravada com um objeto parado a ~31 cm, dentro da zona ativa: o repouso dela parece uma mão parada. Fica fora da coorte e é usada à parte como **teste de estresse** |

## Como usar

```
python -m ml.experiment --raw-dir data/real --cohort real --extended-models --learned-baseline --search grid --leave-one-group-out --refit-development --verify-cpp --tracking-uri sqlite:///data/experiments/mlflow.db
python -m ml.sim2real --real-dir data/real --synthetic-dir data/bootstrap --training-from data/experiments/real/<id>/manifest.json --output reports/experimento_real/sim2real.json
```

Análise exploratória e resultados: [`notebooks/03_dados_reais.ipynb`](../../notebooks/03_dados_reais.ipynb).
