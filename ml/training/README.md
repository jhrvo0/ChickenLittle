# ml/training — Treinamento de Modelos de Classificação de Gestos

Este módulo implementa os algoritmos de aprendizado de máquina para reconhecimento de gestos baseados em distâncias ultrassônicas 1D, conforme as etapas 6, 7, 8 e 9 de `docs/ml_pipeline_spec.md`.

---

## 1. Entradas e Saídas

- **Entradas**:
  - Janelas com as 11 características geradas por `ml/preprocessing`. O experimento completo (`python -m ml.experiment`) lê as sessões brutas e gera as janelas; o treino avulso (`python -m ml.training`) lê o CSV `data/processed/features_dataset.csv`.
- **Saídas**:
  - Bundles treinados (`<modelo>.joblib` com o descritor `<modelo>.meta.json`, mais `best_model.joblib`), em `data/experiments/<coorte>/<id>/models/` no experimento completo e em `data/models/` no treino avulso.
  - Configuração de treino e hiperparâmetros (`TrainingConfig`), registrada nos metadados de cada bundle e no manifesto do experimento.

---

## 2. Modelos Contemplados

Os valores padrão abaixo são os de `TrainingConfig` (`models.py`). O treino avulso usa esses padrões e só os quatro primeiros candidatos. No experimento de referência, a busca de hiperparâmetros (`ml/validation.py`, grade completa) troca os padrões pelos vencedores de cada família, registrados no manifesto ([`reports/experimento/`](../../reports/experimento/README.md)).

1. **Baseline determinístico por regras (`RuleBaselineModel`)**:
   - Classificador sem aprendizado estatístico, baseado em limiares físicos de velocidade ($\Delta d / \Delta t$) e variância ($\sigma^2$).
   - Referência de domínio.
2. **Árvore de decisão (`decision_tree`)**:
   - Padrão: profundidade 5 e 3 amostras por folha. Grade: profundidade de 3 a 16 ou sem limite; 1, 3 ou 5 amostras por folha.
3. **Random Forest (`random_forest`)**:
   - Padrão: 25 árvores, profundidade 6 e 2 amostras por folha. Grade: 25 a 200 árvores; profundidade de 6 a 12 ou sem limite; 1, 2 ou 4 amostras por folha.
4. **MLP compacta (`mlp_compact`)**, com padronização no pipeline:
   - Padrão: camadas 16×8 e alfa 0,001. Grade: arquiteturas de 16 a 128×64 neurônios; alfa de 0,0001 a 0,1.
5. **Baseline aprendido: regressão logística (`logistic_regression_baseline`)**, com padronização no pipeline e `--learned-baseline`:
   - É o modelo aprendido mais simples capaz de prever as quatro classes; os outros precisam superá-lo. Padrão: C = 1,0. Grade: C de 0,01 a 1000.
6. **KNN (`knn`) e AdaBoost (`adaboost`)**, candidatos de comparação, com `--extended-models`:
   - KNN, com padronização no pipeline. Padrão: k = 7 com pesos pela distância. Grade: k de 1 a 15, pesos uniformes ou pela distância.
   - AdaBoost sobre árvores. Padrão: 50 estimadores, taxa 0,5 e árvore base de profundidade 1 (toco). Grade: 100 a 800 estimadores; taxa 0,5 ou 1,0; árvore base de profundidade 1 a 4.

A seleção do modelo embarcado (`select_best_embeddable_bundle`) considera só árvore, Random Forest e MLP, que o exportador C++ cobre. Ela combina F1-macro e F1 de eventos na validação, falsos acionamentos em NEUTRAL e memória estimada; o teste reservado não participa.
