# Experimento de referência

Esta pasta guarda o registro do experimento que sustenta o relatório e o notebook [`02_modelagem_validacao.ipynb`](../../notebooks/02_modelagem_validacao.ipynb). O registro atual é o experimento `20261201T230248_7b8c0c14`, executado a partir do commit `b3cacfb` com a árvore limpa (`git_dirty: false`), sobre o dataset bootstrap de hash `38ad556d…`.

| Arquivo | Conteúdo |
|---|---|
| `manifest.json` | identificação do experimento, hash do dataset, divisão por participante, configuração, busca de hiperparâmetros (perfil da grade em `profile`; por família, a grade avaliada em `search_space`, todas as combinações e os vencedores na borda da grade em `boundary_hits`), validação cruzada fold a fold, comparação estatística, exportação C++ e identificadores do MLflow |
| `evaluation.json` | métricas de cada modelo na validação e no teste reservado: F1-macro com IC 95% por bootstrap de blocos (`test_f1_macro_ci95`), acurácia, métricas por classe, matriz de confusão, falsos acionamentos, memória estimada e latência; no topo, a diferença pareada entre o modelo selecionado e o baseline (`selected_vs_baseline_test_diff`) |

Os dois arquivos são cópias do que o experimento grava em `data/experiments/synthetic/<id>/`, pasta que não é versionada por conter modelos e artefatos pesados.

## Como reproduzir

Depois desta execução, as grades de Random Forest e AdaBoost foram ampliadas e a busca da MLP passou a respeitar o orçamento de flash da ESP32, por causa da coorte real ([`../experimento_real/`](../experimento_real/)). Para repetir o protocolo original, use o código do commit da execução (`git checkout b3cacfb`) e, na raiz do repositório, com o ambiente virtual ativo:

```
python -m ml.experiment --raw-dir data/bootstrap --cohort synthetic --extended-models --learned-baseline --search grid --leave-one-group-out --verify-cpp --tracking-uri sqlite:///data/experiments/mlflow.db
```

Leva cerca de 10 minutos numa CPU. O comando usa a grade completa da busca, com 151 combinações, que é o padrão de `--search-profile` (`full`). O perfil `compact`, com 49 combinações, é o do retreino agendado no Airflow; com ele, os números não coincidem com os desta pasta.

O experimento usa semente 42 e o dataset versionado em [`data/bootstrap/`](../../data/bootstrap/). Na repetição de 11/12/2026 em macOS ARM64 com Python 3.13.5, o F1-macro de teste da MLP (0,9824) e da regressão logística (0,9534) coincidiu com a referência, mas o da Random Forest foi 0,9644 ante 0,9694 no registro original. Compare os manifestos para conferir o ambiente e a configuração selecionada.

Para atualizar esta pasta com uma execução nova, copie `manifest.json` e `evaluation.json` da pasta do experimento, regenere as figuras e o `tabelas.json` do relatório com `python -m ml.report_assets data/experiments/synthetic/<id>` e reexecute o notebook 02. Sem compilador C instalado, retire `--verify-cpp` do comando.
