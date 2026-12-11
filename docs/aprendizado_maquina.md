# Aprendizado de Máquina (2026.6, 2ª unidade): requisitos × repositório

Este documento cruza a especificação de projeto da disciplina com o que o MotionLab entrega e indica como reproduzir cada item. O trabalho tem duas coortes: o dataset bootstrap **simulado**, em que o protocolo foi desenvolvido, e uma coorte **real** de seis pessoas gravada com a ESP32, usada no treino final, no comparativo simulado × real × misto e em um teste de estresse. O problema de ML é a **classificação de gestos** (NEUTRAL, APPROACH, RETREAT, HOLD) a partir de janelas de 10 leituras do HC-SR04 e do TCRT5000, com 11 features por janela.

## Como rodar

| O quê | Comando (raiz do repositório) |
|---|---|
| Solução completa (broker, dispositivo simulado, ingestão, banco de dados, Airflow, MLflow, API, dashboard) | `docker compose up --build` |
| Consultar o banco de dados da stack | `docker compose exec postgres psql -U motionlab -d motionlab -c "select count(*) from samples"` |
| Conferir a solução no ar, inclusive com serviços derrubados de propósito | `python ops/mlops/verify_stack.py --faults` |
| Experimento de referência, sem Docker (cerca de 10 minutos) | `python -m ml.experiment --raw-dir data/bootstrap --cohort synthetic --extended-models --learned-baseline --search grid --leave-one-group-out --verify-cpp --tracking-uri sqlite:///data/experiments/mlflow.db`, o mesmo de [`reports/experimento/README.md`](../reports/experimento/README.md). Usa a grade completa da busca (`--search-profile full`, o padrão); `--search-profile compact` usa a grade reduzida do Airflow e não reproduz os números de referência. Sem compilador C, retire `--verify-cpp` |
| Experimento com dados reais (cerca de 11 minutos) e comparativo simulado × real × misto | os comandos de [`reports/experimento_real/README.md`](../reports/experimento_real/README.md), sobre `data/real/` |
| Reexecutar os notebooks de EDA e de modelagem | `pip install -r requirements-notebook.txt` e depois `jupyter nbconvert --to notebook --execute --inplace notebooks/01_eda_bootstrap.ipynb` (idem para `02_modelagem_validacao.ipynb` e `03_dados_reais.ipynb`) |
| Resumo automático de outro experimento, em notebook | `python -m ml.academic_notebook data/experiments/<coorte>/<id>` |
| Interface do MLflow local | `mlflow ui --backend-store-uri sqlite:///data/experiments/mlflow.db` |

Endereços com Docker: dashboard em <http://127.0.0.1:8767>, API em <http://127.0.0.1:8768>, MLflow em <http://127.0.0.1:5000> e Airflow em <http://127.0.0.1:8080> (sem login).

## Matriz de requisitos

| Requisito da especificação | Onde está | Situação |
|---|---|---|
| Leitura do bootstrap dataset | `data/bootstrap/motionlab_bootstrap.csv` (versionado, com hash conferido por teste); gerador em `ml/collection/` | Atendido; o dataset é **simulado**. Coorte real versionada em `data/real/` (18.505 leituras, 6 pessoas, exclusões em `exclusions.json`) |
| EDA em notebook com estatísticas descritivas | `notebooks/01_eda_bootstrap.ipynb`, escrito e executado no Jupyter sobre o dataset versionado; `notebooks/03_dados_reais.ipynb`, com a EDA da coorte real e a comparação com o simulado | Atendido |
| Tratamento de dados com justificativa | Seção 5 do notebook 01 (ausentes, limites, ruído, janelas, atributos, codificação e normalização); `ml/preprocessing/` | Atendido |
| Mínimo de 5 visualizações interpretadas | 10 visualizações no notebook 01 e 8 no notebook 02, todas geradas por código e seguidas de interpretação; o relatório usa 9 figuras de `reports/figuras-am/`; cada experimento ainda grava 5 figuras de EDA (`ml/eda.py`) | Atendido |
| Holdout | `split_windows_grouped`: participantes de teste reservados antes da EDA | Atendido |
| Incerteza da estimativa de teste | IC 95% do F1-macro de teste por bootstrap de blocos (bloco = trecho contínuo de janelas de mesmo rótulo na sessão; 2.000 reamostragens): `test_f1_macro_ci95` em `evaluation.json` e `test_f1_ci_low`/`test_f1_ci_high` no MLflow. A diferença pareada entre o modelo selecionado e o baseline fica em `selected_vs_baseline_test_diff` | Atendido nesta revisão; com 2 participantes no teste, o IC mede a variação entre episódios desses participantes, não entre pessoas, e é otimista |
| Validação cruzada | `StratifiedGroupKFold` (5 folds, estratificado por classe e agrupado por participante), com `GroupKFold` como alternativa quando uma classe não aparece em grupos suficientes (`ml/validation.py`) | Atendido; o k-fold estratificado comum vazaria janelas sobrepostas da mesma pessoa |
| Leave-One-Out | `LeaveOneGroupOut` (um participante por vez) | Atendido; LOO por janela não é aplicável (janelas sobrepostas) |
| Estabilidade, sobreajuste, subajuste e generalização | Desvio entre folds, F1 de treino × validação por fold e diagnóstico `fit_diagnosis`: `overfitting` se treino − validação > 0,10 (verificado primeiro), `underfitting` se o F1 de treino fica abaixo de 0,75, senão `balanced`; holdout com IC 95% | Atendido; os limiares são convenções do projeto, não testes estatísticos |
| Otimização de hiperparâmetros (Grid/Random) | `search_hyperparameters` em `ml/validation.py`, `--search grid` ou `--search random`, com dois perfis de grade (`--search-profile`): `full`, 194 combinações nas 6 famílias desde 03/12 (151 no experimento simulado de referência, do commit `b3cacfb`); `compact`, 49 combinações, recorte da completa, no retreino do Airflow. O manifesto registra o perfil, a grade avaliada (`search_space`) e os vencedores na borda (`boundary_hits`) | Atendido. No simulado, nenhum vencedor ficou em borda expansível: os que tocam a borda estão em limites naturais (1 amostra por folha, k = 1, taxa 1,0 do AdaBoost). No real, só o AdaBoost terminou em bordas ampliáveis (100 estimadores e árvore base de profundidade 6); a grade não foi ampliada de novo porque ele ocupa ~190 kB e não cabe na placa, e os números dele são um limite inferior |
| Baseline justificado | Regressão logística (`logistic_regression_baseline`), o modelo aprendido mais simples capaz de prever as quatro classes, com o C ajustado na mesma busca dos outros modelos para a comparação não favorecê-los; regras de domínio (`rule_baseline`) como referência adicional | Atendido |
| ≥ 3 modelos da lista (KNN, Árvore, RF, AdaBoost, MLP) | Árvore, Random Forest e MLP; **KNN e AdaBoost** com `--extended-models`. A profundidade da árvore base do AdaBoost entra na busca (`ada_base_depth`) | Atendido: os 5 da lista |
| Visualizações de comparação e análise crítica | Matrizes de confusão, F1 por classe, gráfico treino × validação, F1 por participante deixado de fora (LOGO), seção crítica do notebook | Atendido |
| Comparação estatística dos modelos | Friedman nos folds do LOGO e Wilcoxon pareado contra o melhor, com correção de Holm (`compare_models_statistically`) | Atendido |
| MLflow: parâmetros, métricas, artefatos, modelo salvo | `ml/tracking.py`; o modelo selecionado vai para o Model Registry (`motionlab-gesture-classifier`) | Atendido |
| MLflow: múltiplos experimentos | Três por coorte: `MotionLab-<coorte>-baseline` (baselines), `MotionLab-<coorte>` (modelos comparados e o selecionado) e `MotionLab-<coorte>-hiperparametros` (um run por combinação da busca) | Atendido |
| Sistema embarcado e MQTT | ESP32 real (`firmware/`) com MQTT/TLS. No Compose, o serviço `device` (`simulator/mqtt_device.py`) publica uma leitura por mensagem, a cada 70 ms, no mesmo tópico e contrato da placa; o serviço `publisher` envia as sessões rotuladas de demonstração | Atendido; as leituras do Compose são **simuladas** |
| Recepção e persistência | `ml/mqtt_ingestion.py` grava no PostgreSQL (`ml/database.py`): leituras do dispositivo na tabela `samples` e sessões rotuladas em `labelled_sessions` e `labelled_samples`, com cópia de origem em JSONL (`data/raw`). A confirmação ao broker só sai depois da gravação. Fora do Docker, o mesmo código usa SQLite | Atendido |
| Pipeline com Airflow: ingestão, preparação e dados prontos para o treino | `ops/mlops/dags/motionlab_experiment.py`: `configuration` → `ingest` (na coorte DEMO, bootstrap + sessões MQTT lidas do PostgreSQL, em um snapshot identificado pelo hash) → `prepare` (validação, filtro, janelas e atributos em CSV) → `new_data` → `train` (recalcula as janelas do mesmo snapshot e usa a grade compacta) → `publish` | Atendido; roda na subida e a cada 15 minutos, e pula o treino quando não há dados novos |
| Modelo integrado ao pipeline e inferências por API | Na stack padrão, o DAG treina, registra no MLflow e publica o modelo DEMO; `ml/inference_api.py` carrega a publicação, classifica todas as janelas das sessões novas e as leituras do dispositivo, e separa a acurácia das sessões que o modelo não viu no treino. Os resultados reais são servidos como referência versionada | Atendido |
| Monitoramento em tempo de execução | `GET /v1/monitor` (estado de cada serviço, ritmo da telemetria, inferências, último treino) e `GET /v1/telemetry` (leituras recentes do dispositivo), em `ml/inference_api.py` e `ml/monitoring.py` | Atendido: a API mede e o dashboard mostra em **Motion Intelligence → Operação** (`http://127.0.0.1:8767/#intelligence/ops`), com os serviços, as leituras do dispositivo ao vivo, os indicadores e o caminho dos dados |
| Dashboard interativo | MotionLab, painel Motion Intelligence, em quatro níveis: sinais ao vivo; modelos e experimentos (métricas, matriz de confusão, Grid Search); inferências (previsões, acerto por janela em sessões novas, linha do tempo de cada sessão); operação (dados que chegam por MQTT e passam pelo banco, serviços e pipeline em tempo de execução) | Atendido com aplicação própria (a especificação cita Streamlit/Dash como exemplos). O item sobre métricas de Projeto 6 não se aplica: o grupo não cursa a disciplina |
| Docker Compose com execução em um único comando | `docker-compose.yml` na raiz (inclui `ops/mlops/compose.yaml`) | Atendido nesta revisão; ver limites |
| README com equipe, nome, instruções e Google Sites | `README.md` | Atendido após o merge do branch `docs/ajustes-checkpoint` (link do Google Sites) |
| Relatório no template SBC | `reports/relatorio_aprendizado_maquina.md` (texto); `.docx` e `.pdf` gerados por `python -m ml.report_document --pdf` a partir do template; figuras e `tabelas.json` gerados por `python -m ml.report_assets` | Atendido: 18 páginas, com a Seção 6 de dados reais, com margens, fontes, legendas e o limite de 10 linhas do resumo conferidos no PDF; os números das tabelas são conferidos contra o experimento por teste. Autores e e-mails preenchidos (os quatro integrantes de AM) |

## O que mudou nesta revisão

Revisão de 03/12 (dados reais):

- **Coorte real** em `data/real/`: 8 sessões de 6 pessoas pela coleta guiada do dashboard, com etapas de preparo e trechos (`capture_segment`). Exclusões auditáveis em `exclusions.json`; a p05, gravada com um objeto parado na zona ativa, é usada à parte como **teste de estresse**.
- **Experimento real** `20261203T185532_747c47b8` e **comparativo simulado × real × misto** (`python -m ml.sim2real`), em [`reports/experimento_real/`](../reports/experimento_real/README.md); figuras e tabelas em [`reports/figuras-am-real/`](../reports/figuras-am-real/); notebook [`03_dados_reais.ipynb`](../notebooks/03_dados_reais.ipynb); Seção 6 do relatório.
- **Reajuste no desenvolvimento** (`--refit-development`): depois da escolha na validação, os modelos são reajustados com treino + validação antes do teste.
- **MLP limitada à placa:** a busca só escolhe redes que cabem nos 32 KB de flash da ESP32; as maiores ficam registradas em `over_embedded_budget`.
- **Grades ampliadas** onde o vencedor real ficou na borda (Random Forest com 10 árvores; AdaBoost com taxa 0,25 e árvore base de profundidade 6). O experimento simulado de referência continua o do commit `b3cacfb`, com a grade da época.

Revisão de 01/12:

- **Experimento de referência novo** (`20261201T230248_7b8c0c14`), executado a partir do commit `b3cacfb` com a árvore limpa. Resultados na seção seguinte.
- **Grade de busca ampliada e dois perfis** (`--search-profile`): `full`, com 151 combinações nas 6 famílias, no experimento de referência; `compact`, com 49, recorte da completa, no retreino do Airflow, que roda com 1 CPU. Na grade anterior, quase todo vencedor ficava na borda. O manifesto passa a registrar o perfil, a grade avaliada (`search_space`) e os vencedores na borda (`boundary_hits`), com a marca de limite natural.
- **AdaBoost com a profundidade da árvore base na grade** (`ada_base_depth`, de 1 a 4). Antes ele usava sempre tocos (árvores de profundidade 1).
- **Diagnóstico de ajuste novo:** `overfitting` se treino − validação > 0,10 (verificado primeiro); `underfitting` se o F1 de treino fica abaixo de 0,75; senão `balanced`. Antes, o subajuste exigia treino e validação abaixo de 0,60.
- **Intervalo de confiança do teste:** IC 95% do F1-macro de teste por bootstrap de blocos, com 2.000 reamostragens, em `evaluation.json` (`test_f1_macro_ci95`) e no MLflow (`test_f1_ci_low`, `test_f1_ci_high`). A diferença pareada entre o modelo selecionado e o baseline fica em `selected_vs_baseline_test_diff`.
- **PostgreSQL na stack:** a ingestão grava no banco as leituras e as sessões recebidas por MQTT, e a tarefa `ingest` do DAG lê as sessões de lá.

Revisão de 30/11:

- **Baseline de regressão logística** (`logistic_regression_baseline`), ajustada na mesma busca dos outros modelos. Ela substituiu a árvore de profundidade 1, que só previa 2 das 4 classes.
- **MLflow em três experimentos** por coorte (baseline, comparação de modelos e hiperparâmetros) e o modelo selecionado no Model Registry.
- **Dataset bootstrap versionado** em `data/bootstrap/` e dois notebooks escritos e executados no Jupyter (EDA e modelagem), no lugar do notebook gerado.
- **Airflow agendado:** o DAG ganhou a tarefa de ingestão e passou a rodar na subida e a cada 15 minutos no `docker compose up` padrão.

Revisão de 16/11:

- **Corpus bootstrap com 12 participantes** (padrão de `ml.collection`): o teste externo passa a ter 2 participantes e o LOGO (10 folds) deixa de coincidir com o k-fold (5 folds).
- **`StratifiedGroupKFold`** na validação cruzada e na busca, que é o k-fold estratificado da especificação sem misturar participantes.
- **Comparação estatística** (`model_comparison` no manifesto): Friedman e Wilcoxon com Holm, também no notebook e no relatório.
- **Simulador a 70 ms**, o período do firmware (antes 75 ms), e **variação entre participantes na demo** publicada por MQTT (antes os cinco eram idênticos, o que deixava a avaliação da demo otimista).
- **`ml/report_assets.py`** gera figuras e `tabelas.json` do relatório a partir do experimento; o relatório foi reescrito com essas tabelas, referências bibliográficas e a comparação estatística.

Revisão de 12/11 (texto da época; os trechos “desde ...” dizem o que mudou depois):

- **KNN e AdaBoost** entraram como candidatos de comparação. KNN usa `StandardScaler` em pipeline; AdaBoost usava árvores de profundidade 1 (desde 01/12, a profundidade da árvore base entra na busca). Os dois ficam fora da seleção do modelo embarcado, porque o exportador C++ cobre só árvore, floresta e MLP.
- **Busca de hiperparâmetros** por família de modelo, com Grid Search ou Random Search e k-fold agrupado por participante nos grupos de desenvolvimento (desde 16/11, `StratifiedGroupKFold`, com `GroupKFold` como alternativa). O vencedor de cada família é aplicado antes do treino final. Cada combinação vira um run no experimento MLflow `...-hiperparametros`.
- **Diagnóstico de ajuste:** a validação cruzada passou a registrar o F1 de treino de cada fold, a diferença treino-validação e um rótulo (`overfitting`, `underfitting` ou `balanced`). Os limiares eram 0,10 de diferença e F1 abaixo de 0,60 (desde 01/12, o subajuste usa o F1 de treino abaixo de 0,75). São convenções do projeto.
- **O DAG do Airflow** passa a rodar a comparação estendida e o Grid Search (desde 01/12, com a grade compacta).
- **`docker-compose.yml` na raiz:** `docker compose up --build` sobe a solução inteira.
- **Notebook:** novas seções de tratamento de dados, otimização e sobreajuste; o caminho do experimento fica relativo à raiz (desde 30/11, dois notebooks escritos no Jupyter).

## Resultado com dados reais

Experimento `20261203T185532_747c47b8`, do commit `471d66f`, com a árvore limpa: 15.849 leituras e 7.301 janelas de cinco pessoas (desenvolvimento p01 a p04, teste p06), depois das exclusões. F1-macro:

| Modelo | Validação (4 folds) | Diagnóstico | Teste na p06 [IC 95%] | Memória |
|---|---|---|---|---|
| MLP 32×16 (selecionada para a placa) | 0,882 ± 0,059 | equilibrado | 0,841 [0,653; 0,956] | 4,0 kB |
| KNN | 0,845 ± 0,059 | sobreajuste | 0,842 [0,666; 0,934] | 264,7 kB |
| Regressão logística (baseline) | 0,803 ± 0,046 | equilibrado | 0,741 [0,587; 0,849] | 0,3 kB |
| Random Forest | 0,771 ± 0,153 | sobreajuste | 0,878 [0,693; 0,952] | 92,8 kB |
| AdaBoost | 0,763 ± 0,199 | sobreajuste | 0,871 [0,692; 0,962] | 190,6 kB |
| Árvore de decisão | 0,718 ± 0,190 | sobreajuste | 0,752 [0,577; 0,911] | 0,7 kB |
| Regras (referência) | 0,676 ± 0,082 | subajuste | 0,745 [0,596; 0,839] | 0,5 kB |

No teste, a MLP supera o baseline linear: diferença pareada +0,100, IC 95% [0,026; 0,168], sem o zero. Com 4 folds, os testes estatísticos entre modelos têm pouco poder (Friedman p = 0,180).

**Simulado × real × misto** (pessoa real deixada de fora, 5 rodadas, F1-macro médio, hiperparâmetros escolhidos dentro de cada rodada): só simulado 0,59–0,64 nos modelos aprendidos, abaixo das regras (0,69); só real, MLP 0,863; simulado + real, MLP 0,875, e a árvore sobe de 0,672 para 0,858. A mediana de `v_peak` é de 4 a 28 cm/s nas janelas reais e de 298 a 516 cm/s nas simuladas, mas retirar esse atributo não fecha a lacuna (MLP 0,628 → 0,662; Random Forest 0,661 → 0,576): a mudança de domínio está espalhada pelos atributos.

**Robustez** (`reports/experimento_real/robustez.json`): em dez sementes, a MLP fica em 0,818 ± 0,021 na p06 (de 0,794 a 0,857), sempre acima do baseline (0,741); recolocar os trechos excluídos não muda o resultado (0,819). Com pesos por amostra calculados só no treino de cada rodada (cada pessoa real de fora, dez sementes), o F1-macro da MLP quase não muda (0,858 sem peso, 0,861 por classe, 0,865 por classe e pessoa), mas o recall de aproximar/afastar sobe de 0,78/0,75 para 0,84/0,80, com FAR no repouso de 2,0% para 2,3%; o modelo do experimento não muda.

**Estabilizador de eventos** (`reports/experimento_real/estabilizador.json`, `python -m ml.stabilizer_calibration`): o calibrado no simulador repetia disparos no segurar de 10 s (F1 por episódio de 0,36 na p06). Recalibrado numa grade de 288 configurações com previsões fora do treino de p01–p04 (MLP treinada nas outras três), critério fixado antes (F1 por episódio médio; empate → menos comandos indevidos por minuto) e avaliado uma vez na p06 e na p05 depois de congelado: confiança 0,8, 2 janelas, espera de 3 s e rearme só após o repouso. Na p06, o F1 por episódio vai de 0,36 para 0,73 (duplicados 23 → 1, falsos 19 → 6, um episódio perdido); na p05, os comandos indevidos caem de 38,9 para 2,6 por minuto, sem resolver o objeto na zona. O padrão de `StabilizerConfig` e o runtime mantêm a configuração original.

**Teste de estresse (p05):** com um objeto parado a 31 cm, todos os modelos, em todos os regimes, dispararam gesto em 100% do repouso (F1-macro de 0,20 a 0,50).

**Verificação da stack em 03/12:** depois de a API passar a mostrar o experimento real, o verificador foi atualizado e aprovou as 18 conferências sem falhas injetadas na stack em execução ([evidências](evidencias/am-2026-12-03/README.md)).

## Resultado de referência (corpus simulado, seed 42)

Experimento `20261201T230248_7b8c0c14`, executado a partir do commit `b3cacfb`, com a árvore limpa, sobre o dataset bootstrap (hash `38ad556d…`): 4.303 leituras, 1.918 janelas, 12 participantes simulados (7 de treino, 3 de validação e 2 de teste: sim_p04 e sim_p10). Comando: o da tabela “Como rodar” (grade completa, com `--verify-cpp`); leva cerca de 10 minutos em uma CPU. Os números descrevem o simulador, não pessoas reais. Manifesto e avaliação em [`reports/experimento/`](../reports/experimento/README.md).

| Modelo | F1 SGKF (5 folds) | F1 LOGO (10 folds) | F1 treino | Diagnóstico | F1 teste [IC 95%] |
|---|---|---|---|---|---|
| MLP 64×32 (selecionado) | 0,985 ± 0,013 | 0,982 ± 0,019 | 1,000 | equilibrado | 0,982 [0,955; 1,000] |
| Regressão logística (baseline) | 0,977 ± 0,010 | 0,981 ± 0,010 | 0,994 | equilibrado | 0,953 [0,903; 0,988] |
| AdaBoost | 0,966 ± 0,017 | 0,964 ± 0,021 | 1,000 | equilibrado | 0,970 [0,934; 0,992] |
| Random Forest | 0,946 ± 0,031 | 0,941 ± 0,038 | 0,998 | equilibrado | 0,969 [0,938; 0,991] |
| KNN | 0,923 ± 0,018 | 0,925 ± 0,026 | 1,000 | equilibrado | 0,903 [0,839; 0,946] |
| Árvore de decisão | 0,909 ± 0,033 | 0,904 ± 0,042 | 1,000 | equilibrado | 0,916 [0,852; 0,960] |
| Regras (referência) | 0,530 ± 0,014 | 0,529 ± 0,024 | 0,531 | subajuste | 0,546 [0,479; 0,588] |

F1 de treino e diagnóstico vêm do SGKF; no LOGO o diagnóstico é o mesmo. A árvore (diferença treino − validação de 0,091) e o KNN (0,077) ficam perto do limiar de sobreajuste, 0,10.

Vencedores da busca, pelo F1-macro médio na validação cruzada: regressão logística com C = 100; árvore com profundidade 16 e 1 amostra por folha; Random Forest com 50 árvores, profundidade 12 e 1 amostra por folha; KNN com k = 1; AdaBoost com 400 estimadores, taxa 1,0 e árvore base de profundidade 3; MLP 64×32 com alfa 0,001. Nenhum vencedor ficou em borda expansível da grade; os que estão na borda estão em limites naturais (1 amostra por folha, k = 1, taxa 1,0 do AdaBoost).

Comparação estatística nos 10 folds do LOGO: Friedman com estatística 52,21 (p = 1,7 × 10⁻⁹), ou seja, os modelos não têm todos o mesmo desempenho. A MLP tem o melhor posto médio, mas **não** é significativamente melhor que a regressão logística (Wilcoxon, p = 0,578) nem que o AdaBoost depois da correção de Holm (p = 0,074). Ela supera Random Forest, KNN, árvore e regras (p = 0,012 com Holm). Os folds compartilham dados de treino, então os testes indicam tendência, não independência estrita. No teste reservado, a diferença pareada MLP − regressão logística é +0,029, com IC 95% [−0,005; 0,073], que inclui zero.

Modelo selecionado para a ESP32: MLP 64×32. A escolha usa a validação e a memória estimada, só entre os modelos que o exportador C++ cobre (árvore, Random Forest e MLP); o teste não participa dela. A memória estimada pelos parâmetros da MLP é de 12.008 bytes; a da regressão logística, de 280 bytes, cerca de 43 vezes menos, sem diferença significativa de desempenho. Paridade Python/C++ nas 320 janelas do teste: 100%. A MLP 64×32 fica como referência do simulado. O firmware inclui a MLP 32×16 da coorte real (`20261203T185532_747c47b8`). Figuras e tabelas completas: [`reports/figuras-am/`](../reports/figuras-am/) e [`tabelas.json`](../reports/figuras-am/tabelas.json).

O resultado anterior, com 5 participantes, está registrado em [entrega_am_2026-11-15.md](entrega_am_2026-11-15.md).

## Limites e pendências

- **Relatório SBC de AM:** o [texto](../reports/relatorio_aprendizado_maquina.md) é a fonte; `python -m ml.report_document --pdf` gera o [editável](../reports/relatorio_aprendizado_maquina.docx) no template e o [PDF](../reports/relatorio_aprendizado_maquina.pdf). Autores: os quatro integrantes que cursam AM (João Pedro Rodrigues participa só de Sistemas Embarcados). Ao mudar o texto, gerar de novo o `.docx` e o PDF.
- **Docker:** em 01/12, o Compose da raiz foi compilado e iniciado do zero em uma cópia limpa do commit `b3cacfb`. O DAG completou as seis tarefas na subida, com o treino da grade compacta em menos de 5 minutos; a execução agendada seguinte encerrou sem treinar, porque não havia dados novos; e a das 23:30 UTC retreinou e publicou sozinha, depois que chegaram sessões novas. O verificador `--faults` aprovou as 26 conferências, incluindo PostgreSQL, MLflow de hiperparâmetros e a recuperação de consumidor, broker, API, MLflow e banco. Evidências em [`evidencias/am-2026-12-01/`](evidencias/am-2026-12-01/README.md); a verificação de 15/11, anterior ao PostgreSQL e à grade nova, está em [entrega de AM](entrega_am_2026-11-15.md). A execução é uma demonstração simulada; não comprova desempenho físico.
- **Dados reais:** coorte pequena (cinco pessoas, uma no teste, montagens de bancada com o mesmo sensor) e gestos guiados em tempos fixos. Ampliar com pessoas de fora do grupo e ritmo livre é o próximo passo.
- **Intervalo de confiança otimista:** com 2 participantes no teste, o IC 95% mede a variação entre episódios desses participantes, não entre pessoas; por isso é otimista, e a incerteza para pessoas novas tende a ser maior.
- **Modelo na ESP32:** a MLP 32×16 treinada com dados reais foi gravada em 09/12. O [diagnóstico de bancada](evidencias/embarcados-2026-12-09/diag-placa-mlp-real.txt) registrou o tempo de inferência e a memória livre em um ensaio curto.
- **Airflow:** o retreino agendado usa a grade compacta (49 combinações) e os dados que chegam à stack. O modelo que ele publica não reproduz os números do experimento de referência.
- **Dashboard:** é a aplicação MotionLab, não Streamlit ou Dash; vale confirmar com o professor que atende ao requisito.
