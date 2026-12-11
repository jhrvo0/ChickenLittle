# MotionLab · Índice da entrega

**Grupo 5 · CESAR School · Sistemas Embarcados e Aprendizado de Máquina**
Repositório: <https://github.com/jhrvo0/ChickenLittle> · Página do projeto: <https://sites.google.com/view/motionlab-grupo5>

| Integrante | GitHub | Responsabilidade |
|---|---|---|
| João Henrique R. V. de Oliveira | @jhrvo0 | Representação e coordenação |
| Antônio Jose Paes de Andrade Junior | @AntonioPaess | Hardware, sensores e montagem |
| Marco Antônio Maciel | @oMarcoMaciel | Aprendizado de máquina e avaliação dos modelos |
| Jorge Dias | @Jorgedias96 | Interface e experiências interativas |
| João Pedro Rodrigues | @Joaopdornelas | Comunicação e integração Wi-Fi/MQTT (só Sistemas Embarcados) |

---

## 1. O projeto em uma página

O MotionLab é um sistema de **interação por gestos sem contato**. Uma ESP32 lê um sensor ultrassônico (HC-SR04) e um infravermelho (TCRT5000) a cada 70 ms. Um modelo de aprendizado de máquina reconhece quatro gestos (neutro, aproximar, afastar e segurar), que controlam desenho, música e slides no computador.

```text
HC-SR04 + TCRT5000 ──► ESP32 / FreeRTOS ──┬── USB · JSON Lines ──► servidor local ──► dashboard MotionLab
                          │ TinyML (MLP)  │
                          └───────────────┴── Wi-Fi · MQTT/TLS ──► Mosquitto ──► consumidor ──► JSONL / SQLite
                                                                                      │
                                     Airflow (preparação → treino/validação → publicação)
                                                    │                     │
                                                 MLflow             API de inferência ──► dashboard
```

| Números | |
|---|---|
| Código Python (aplicação, ML, MLOps) | ~22.700 linhas |
| Firmware C++ (ESP32, FreeRTOS) | ~6.100 linhas |
| Interface web (HTML, CSS, JS) | ~3.100 linhas |
| Testes automatizados | [Suíte Python e testes de interface](../README.md#testes-e-reprodutibilidade) |
| Modelos comparados | 5 modelos, a regressão logística como baseline e as regras como referência |
| Modelo embarcado (MLP 32×16, teste real em uma pessoa) | F1-macro 0,841 (IC 95% de 0,653 a 0,956), com 9,5% de falsos acionamentos por janela em repouso |
| Modelo de referência (MLP 64×32, teste externo simulado) | F1-macro 0,982 (IC 95%: 0,955 a 1,000), zero falsos acionamentos; sem diferença significativa para o baseline |

---

## 2. Sistemas Embarcados

### 2.1 Hardware

| Item | Onde está | Evidência |
|---|---|---|
| Lista de componentes e pinos (GPIO5 TRIG, GPIO34 ECHO, GPIO35 IR) | [`firmware/main/pinout_config.h`](../firmware/main/pinout_config.h) | [Ligações verificadas na bancada](bench_verified_wiring.md) |
| Divisor resistivo do ECHO (5 V → ~2,83 V) | [`docs/hardware_safety.md`](hardware_safety.md) | [Foto do divisor](fotos-bancada/detalhe-divisor.jpg) |
| Esquemático e netlist | [`hardware/netlist/motionpet_atual_sem_lcd.json`](../hardware/netlist/motionpet_atual_sem_lcd.json), [`schematics/`](../schematics/) | [Figura do circuito](figuras/circuito.png) |
| Simulação Wokwi | [`hardware/wokwi/montagem_atual/diagram.json`](../hardware/wokwi/montagem_atual/diagram.json) | — |
| Montagem física | — | [Visão geral](fotos-bancada/montagem-geral.jpg), [ESP32](fotos-bancada/detalhe-esp32.jpg), [placas](fotos-bancada/placas-e-divisor.jpg) |

### 2.2 Firmware

| Item | Onde está |
|---|---|
| Tarefas FreeRTOS com prioridades e filas de tamanho fixo: quatro no núcleo 1 (aquisição, inferência, domínio e serial; a do LCD só com LCD físico) e a de rede no núcleo 0 | [`firmware/main/main.cpp`](../firmware/main/main.cpp), [arquitetura](../firmware/main/README.md) |
| Driver dos sensores com timeout e proteção contra eco preso | [`firmware/sensors/sensors_driver.cpp`](../firmware/sensors/sensors_driver.cpp) |
| Protocolo USB JSON Lines v1 com parser estrito, sem alocação dinâmica | [`firmware/communication/jsonl_protocol.cpp`](../firmware/communication/jsonl_protocol.cpp), [especificação](protocol.md) |
| Classificador TinyML embarcado: MLP 32×16 do experimento real `20261203T185532_747c47b8`, exportada para C++ | [Cabeçalho no firmware](../firmware/gestures/tinyml_model.h), [diagnóstico de 09/12](evidencias/embarcados-2026-12-09/diag-placa-mlp-real.txt) |
| Wi-Fi + MQTT 3.1.1 com TLS, QoS 1 e reconexão com backoff | [`firmware/communication/iot_transport.cpp`](../firmware/communication/iot_transport.cpp), [contrato MQTT](mqtt_iot_v1.md) |
| Build reproduzível: plataforma fixada (Espressif 32 7.0.1, Arduino-ESP32 2.0.17); RAM estática 16,9% e flash 69,5% (`esp32dev`) | [`firmware/platformio.ini`](../firmware/platformio.ini), [build de 01/12/2026](evidencias/embarcados-2026-12-01/README.md) |

### 2.3 Comunicação e infraestrutura

| Tópico MQTT | Publica | Assina | Conteúdo |
|---|---|---|---|
| `motionlab/v1/devices/<id>/samples` | ESP32 (TLS, QoS 1); na stack Docker, o dispositivo simulado | consumidor → SQLite (bancada); ingestão → PostgreSQL (stack Docker) | uma amostra por mensagem |
| `motionlab/v1/sessions/{demo,synthetic,real}` | coleta/simulador | ingestão → JSONL → Airflow | sessão rotulada completa |
| `motionlab/v1/receipts/<sessão>` | ingestão | publicador | recibo com hash SHA-256 |

- **Ensaio físico de rede:** 432 amostras em 30 s a 70 ms, sem descartes na janela, e reconexão após reiniciar o broker ([relato](motionlab_bancada_iot_2026-11-12.md)).
- **Broker:** Mosquitto local em Docker; broker de rede local com TLS e ACL em [`ops/iot/`](../ops/iot/).

### 2.4 Aplicação (dashboard)

Aplicação web própria com cinco módulos: **Motion Control** (gestos → ações), **Motion Canvas** (desenho pela distância), **Air Music** (notas e efeitos), **Air Slides** (passar slides) e **Motion Intelligence** (sinais ao vivo, modelos e inferências). Toda tela indica a origem do dado: REAL, SINTÉTICO ou DEMO.

- Código: [`terminal/web/`](../terminal/web/)
- Capturas: [início](capturas-motionlab/01-inicio-demo.jpg), [sinais](capturas-motionlab/02-sinais-demo.jpg), [Motion Canvas](capturas-motionlab/03-canvas-demo.jpg), [Motion Intelligence com a API](evidencias/am-2026-11-15/dashboard.jpg)
- Segurança: servidor só em `127.0.0.1`, verificação de Host e Origin, chave por sessão e CSP restritiva.

### 2.5 Documentação

- [README](../README.md) com equipe, execução e limites
- [Relatório final em formato SBC](Projeto_Embarcados_Grupo5.pdf), gerado do LaTeX em [`relatorio_embarcados/`](relatorio_embarcados/) (o `.docx` é a versão de 01/12)
- [Matriz de requisitos de Sistemas Embarcados](sistemas_embarcados.md)
- [Índice completo da documentação](README.md)

---

## 3. Aprendizado de Máquina

Matriz completa da especificação × repositório: [`docs/aprendizado_maquina.md`](aprendizado_maquina.md).

### 3.1 Dados e análise (bloco de 15%)

| Requisito | Entrega |
|---|---|
| Leitura do bootstrap dataset | [`data/bootstrap/motionlab_bootstrap.csv`](../data/bootstrap/README.md): 12 participantes simulados × 2 sessões, 4.303 leituras, 1.918 janelas ([gerador](../ml/collection/synthetic.py)) |
| EDA em notebook | [`notebooks/01_eda_bootstrap.ipynb`](../notebooks/01_eda_bootstrap.ipynb), executado, com 10 visualizações interpretadas e a preparação etapa por etapa; a modelagem do bootstrap está no [notebook 02](../notebooks/02_modelagem_validacao.ipynb) e a análise da coorte real, no [notebook 03](../notebooks/03_dados_reais.ipynb) |
| Estatísticas descritivas | Tabela dos 11 atributos (relatório, Tabela 1) |
| Tratamento com justificativa | Valores ausentes por retenção causal e saturação, mediana e EMA, descarte de janelas ambíguas, padronização só no treino de cada fold |
| ≥ 5 visualizações interpretadas | Entre as figuras do relatório: [classes](../reports/figuras-am/01_classes.png), [traço temporal](../reports/figuras-am/02_trace.png), [atributos por classe](../reports/figuras-am/03_features.png), [leituras inválidas](../reports/figuras-am/04_invalid.png), [correlações](../reports/figuras-am/05_correlations.png), [treino × validação](../reports/figuras-am/06_ajuste.png), [F1 por participante deixado de fora](../reports/figuras-am/07_estabilidade.png), [matrizes de confusão](../reports/figuras-am/08_matrizes.png) e [arquitetura](../reports/figuras-am/09_arquitetura.png). Nos notebooks: 10 visualizações no 01 e 8 no 02 |

### 3.2 Modelagem e validação (bloco de 30%)

| Requisito | Entrega |
|---|---|
| Holdout | No simulado, 2 participantes (320 janelas). No real, p06 (1.420 janelas). A EDA usada no desenvolvimento exclui o holdout. |
| Validação cruzada | `StratifiedGroupKFold`, 5 folds no simulado, estratificados por classe e agrupados por participante. No real, 4 folds, um por pessoa do desenvolvimento. |
| Leave-One-Out | `LeaveOneGroupOut`, 10 folds no simulado e 4 no real. o LOO por janela vazaria janelas sobrepostas da mesma pessoa |
| Estabilidade e ajuste | Desvio entre folds, F1 de treino × validação e diagnóstico: sobreajuste se treino − validação > 0,10; subajuste se o F1 de treino fica abaixo de 0,75 |
| Otimização de hiperparâmetros | Grid Search em 151 combinações no simulado histórico e 194 no real. O retreino do Airflow usa 49 combinações ([código](../ml/validation.py)). No real, o AdaBoost terminou em duas bordas ampliáveis. |
| Baseline | Regressão logística, com o C ajustado na mesma busca; regras de domínio como referência |
| ≥ 3 modelos | Árvore de decisão, Random Forest, AdaBoost, KNN e MLP |
| Comparação crítica | Matrizes de confusão, F1 por classe, IC 95% do F1 de teste por bootstrap de blocos, teste de Friedman e Wilcoxon com correção de Holm |

**Resultados no teste externo (dados simulados, experimento `20261201T230248_7b8c0c14`):**

| Modelo | F1 validação (5 folds) | F1 teste [IC 95%] | Falsos acionamentos |
|---|---|---|---|
| MLP 64×32 (selecionado) | 0,985 | 0,982 [0,955; 1,000] | 0,0% |
| Regressão logística (baseline) | 0,977 | 0,953 [0,903; 0,988] | 0,0% |
| AdaBoost | 0,966 | 0,970 [0,934; 0,992] | 2,4% |
| Random Forest | 0,946 | 0,969 [0,938; 0,991] | 0,6% |
| KNN | 0,923 | 0,903 [0,839; 0,946] | 2,4% |
| Árvore de decisão | 0,909 | 0,916 [0,852; 0,960] | 1,8% |
| Regras (referência) | 0,530 | 0,546 [0,479; 0,588] | 10,2% |

Friedman nos 10 folds do LOGO: p = 1,7 × 10⁻⁹. A MLP tem o melhor posto médio, mas não é significativamente melhor que a regressão logística (Wilcoxon, p = 0,578) nem que o AdaBoost (p = 0,074, com Holm); supera Random Forest, KNN, árvore e regras (p = 0,012, com Holm). No teste, a diferença pareada MLP − baseline é +0,029, com IC 95% [−0,005; 0,073], que inclui zero; com 2 participantes no teste, o IC é otimista. A MLP foi selecionada pela validação e pela memória estimada; o teste não participa da escolha. Exportada para C++, ocupa cerca de 12 KB de flash (estimativa; a regressão logística ocuparia 280 bytes) e reproduz 100% das previsões do Python nas 320 janelas do teste. O firmware inclui a MLP 32×16 da coorte real. O experimento simulado acima é a referência histórica.

**Resultados reais:** a [Tabela 6 do relatório](../reports/relatorio_aprendizado_maquina.pdf) detalha o teste reservado na p06, com F1-macro de 0,841 para a MLP e 0,741 para a regressão logística. No [comparativo aninhado](../reports/experimento_real/README.md), a MLP obteve F1-macro médio de 0,628 com treino simulado, 0,863 com treino real e 0,875 com treino misto.

### 3.3 MLOps (bloco de 25%)

| Requisito | Entrega | Evidência |
|---|---|---|
| MLflow: parâmetros, métricas, artefatos, modelo | [`ml/tracking.py`](../ml/tracking.py); modelo selecionado no Model Registry (`motionlab-gesture-classifier`) | [Captura de 15/11](evidencias/am-2026-11-15/mlflow.jpg), anterior ao experimento de baseline e ao Model Registry |
| MLflow: múltiplos experimentos | Três por coorte: baseline, comparação de modelos e hiperparâmetros (um run por combinação da busca) | idem |
| Aquisição e MQTT | ESP32 física com TLS e simulador no Compose | [Ensaio de rede](motionlab_bancada_iot_2026-11-12.md) |
| Persistência | PostgreSQL no Compose: leituras do dispositivo e sessões rotuladas recebidas por MQTT, com deduplicação; o Airflow lê as sessões do banco. Fora do Docker, SQLite e JSONL | [`ml/database.py`](../ml/database.py), [`ml/mqtt_ingestion.py`](../ml/mqtt_ingestion.py), [`ml/iot_ingestion.py`](../ml/iot_ingestion.py) |
| Pipeline Airflow | DAG agendado a cada 15 minutos, com 6 tarefas: configuração → ingestão → preparação → há dados novos? → treino → publicação; o treino usa a grade compacta da busca (49 combinações) | [DAG](../ops/mlops/dags/motionlab_experiment.py), [execuções de 01/12](evidencias/am-2026-12-01/airflow-dag.log): na subida, sem dados novos e com retreino |
| Integração e API | A API observa dados novos e gera previsões automaticamente | [`ml/inference_api.py`](../ml/inference_api.py), [captura](evidencias/am-2026-11-15/api-status.jpg) |
| Dashboard | Motion Intelligence: sinais ao vivo, métricas, previsões e estado dos serviços | Capturas de 01/12: [operação](../reports/figuras-am/painel_operacao.png) e [modelos e Grid Search](evidencias/am-2026-12-01/painel-modelos.png) |
| Docker com um comando | `docker compose up --build` na raiz | [01/12: 26 conferências com falhas injetadas](evidencias/am-2026-12-01/README.md) e [03/12: 18 conferências, incluindo a referência real](evidencias/am-2026-12-03/README.md) |

### 3.4 Comunicação (bloco de 20%)

- Relatório no template SBC: [PDF](../reports/relatorio_aprendizado_maquina.pdf), [editável](../reports/relatorio_aprendizado_maquina.docx) e [texto](../reports/relatorio_aprendizado_maquina.md)
- Figuras e dados das tabelas gerados por código a partir dos experimentos ([`ml/report_assets.py`](../ml/report_assets.py)). Os valores transcritos para o Markdown são comparados com as saídas versionadas pelos [testes do relatório](../tests/test_report_document.py).

---

## 4. Roteiro de demonstração (cerca de 10 minutos)

1. **Hardware (1 min):** mostrar a montagem e o divisor do ECHO; mão se aproximando e o sinal chegando ao dashboard.
2. **Dashboard (2 min):** Motion Canvas e Air Music respondendo à distância; Motion Control com um gesto disparando uma ação.
3. **Pipeline (3 min):** `docker compose up --build`; sessão chegando pelo MQTT, DAG com as 6 tarefas concluídas no Airflow.
4. **MLflow (2 min):** os três experimentos (baselines, comparação dos 5 modelos e Grid Search), um run da busca e o modelo no Model Registry.
5. **Inferência (1 min):** `/v1/status` da API e as previsões no Motion Intelligence.
6. **Resultados (1 min):** abrir a coorte real, mostrar F1-macro de 0,841 na p06 e explicar o comparativo aninhado entre treino simulado, real e misto.

Para reproduzir tudo a partir de um clone: [README › Instalação e execução](../README.md#instalação-e-execução).

---

## 5. Limitações conhecidas e próximos passos

- **Dados reais:** seis pessoas participaram da coleta guiada. p01 a p04 entram no desenvolvimento, p06 fica para o teste reservado e p05 é o teste de estresse. A amostra é pequena para estimar a generalização a novos usuários.
- **Incerteza do teste:** o bootstrap por episódios usa duas pessoas no teste simulado e uma no real. Os intervalos descrevem a variação entre episódios dos participantes observados.
- **Estabilizador:** a recalibração elevou o F1 por episódio de 0,36 para 0,73 na p06 em avaliação offline. O sistema em execução usa a configuração original.
- **Desempenho na placa:** a MLP real foi gravada em 09/12. O [diagnóstico](evidencias/embarcados-2026-12-09/diag-placa-mlp-real.txt) registrou 307 µs de inferência e máximo de 951 µs em um ensaio curto. A paridade Python/C++ foi medida no computador.
- **Rede:** ensaios longos (10 min), com quedas do broker e do Wi-Fi e com reinício da placa, ainda não foram realizados. O efeito de mover a tarefa de rede para o núcleo 0 (revisão de 12/11) não foi medido. Para IPv6 há uma demonstração entre processos no notebook (`ops/iot/ipv6_demo.py`), ainda não executada com IPv6.
- **Atuador físico:** os gestos acionam música, desenho e slides no computador; não há atuador na placa. Se o enunciado exigir, há um [plano de LED comandado pelo dashboard](plano_atuador_led.md).
