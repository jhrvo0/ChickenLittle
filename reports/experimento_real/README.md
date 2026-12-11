# Experimento com dados reais

Registro do experimento com a coorte real que sustenta a Seção 6 do relatório e o notebook [`03_dados_reais.ipynb`](../../notebooks/03_dados_reais.ipynb): experimento `20261203T185532_747c47b8`, executado a partir do commit `471d66f` com a árvore limpa (`git_dirty: false`), sobre a coorte de [`data/real/`](../../data/real/) depois das exclusões (hash `7a3d39cb…`).

| Arquivo | Conteúdo |
|---|---|
| `manifest.json` | identificação, exclusões aplicadas, divisão por participante (desenvolvimento p01 a p04, teste p06), busca de hiperparâmetros (com as redes da MLP fora do orçamento da ESP32 em `over_embedded_budget`), validação cruzada fold a fold, comparação estatística, reajuste com treino + validação (`refit`), exportação C++ e teste de estresse na p05 (`stress_test`) |
| `evaluation.json` | métricas no teste reservado (p06): F1-macro com IC 95% por bootstrap de blocos, acurácia, métricas por classe, matriz de confusão, falsos acionamentos e memória estimada; diferença pareada entre o modelo selecionado e o baseline |
| `robustez.json` | variação do F1 na pessoa de teste em dez sementes (inicialização e ordem das janelas), o mesmo com os trechos excluídos recolocados e a rodada só simulado com ablação de atributos de velocidade e a análise de pesos por classe e participante |
| `estabilizador.json` | calibração offline do estabilizador em p01 a p04 e avaliação por episódio em p06 (teste reservado) e p05 (estresse) |
| `predictions.json` | inferências do modelo escolhido em cada sessão real, janela a janela (previsto × esperado), marcando a pessoa de teste (`seen_in_training: false`) e o estresse (`stress_test`); a API serve este arquivo na aba Inferências do painel |
| `sim2real.json` | comparativo simulado × real × misto: em cada rodada, uma pessoa real fica de fora e é o teste de três fontes de treino, com os hiperparâmetros escolhidos dentro da rodada (`--tune compact`, validação aninhada); F1-macro por rodada, média, desvio e F1 agregado com IC 95%; e o teste de estresse na p05 em cada regime |

## Como reproduzir

Execute na raiz do repositório com o ambiente virtual ativo. Substitua `<id>` pelo identificador que o primeiro comando imprime. O comparativo usa o manifesto versionado e tem saída na pasta da nova execução.

```
python -m ml.experiment --raw-dir data/real --cohort real --extended-models --learned-baseline --search grid --leave-one-group-out --refit-development --verify-cpp --tracking-uri sqlite:///data/experiments/mlflow.db
python -m ml.sim2real --real-dir data/real --synthetic-dir data/bootstrap --training-from reports/experimento_real/manifest.json --tune compact --workers 4 --output data/experiments/real/<id>/sim2real.json
python -m ml.robustness --output data/experiments/real/<id>/robustez.json
python -m ml.stabilizer_calibration data/experiments/real/<id> --output data/experiments/real/<id>/estabilizador.json
python -m ml.report_assets data/experiments/real/<id> --output data/experiments/real/<id>/figuras
python -m ml.reference_predictions data/experiments/real/<id> --real-dir data/real --output data/experiments/real/<id>/predictions.json
```

O experimento principal leva cerca de 11 minutos numa CPU. O comparativo e a robustez levam alguns minutos adicionais. A execução usa semente 42. Compare as saídas em `data/experiments/real/<id>/` com os arquivos versionados, considerando o novo identificador e as datas da execução.
