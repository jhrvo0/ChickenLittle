# Experimento de referência

Esta pasta guarda o registro do experimento que sustenta o relatório e o notebook [`02_modelagem_validacao.ipynb`](../../notebooks/02_modelagem_validacao.ipynb).

| Arquivo | Conteúdo |
|---|---|
| `manifest.json` | identificação do experimento, hash do dataset, divisão por participante, configuração, todas as combinações da busca de hiperparâmetros, validação cruzada fold a fold, comparação estatística, exportação C++ e identificadores do MLflow |
| `evaluation.json` | métricas de cada modelo na validação e no teste reservado: F1-macro, acurácia, métricas por classe, matriz de confusão, falsos acionamentos, memória estimada e latência |

Os dois arquivos são cópias do que o experimento grava em `data/experiments/synthetic/<id>/`, pasta que não é versionada por conter modelos e artefatos pesados.

## Como reproduzir

Na raiz do repositório, com o ambiente virtual ativo:

```
python -m ml.experiment --raw-dir data/bootstrap --cohort synthetic --extended-models --learned-baseline --search grid --leave-one-group-out --verify-cpp --tracking-uri sqlite:///data/experiments/mlflow.db
```

O experimento é determinístico (semente 42) sobre o dataset versionado em [`data/bootstrap/`](../../data/bootstrap/). As métricas devem coincidir; mudam o identificador e as datas. Pequenas diferenças na terceira casa podem aparecer entre sistemas operacionais, por causa das bibliotecas numéricas.

Para atualizar esta pasta com uma execução nova, copie `manifest.json` e `evaluation.json` da pasta do experimento e reexecute o notebook 02. Sem compilador C instalado, retire `--verify-cpp` do comando.
