# Teste completo do MotionLab (AM + MLOps)

Roteiro para rodar e conferir tudo do zero numa máquina nova: testes automáticos, experimento de
ML, modelo, figuras, stack Docker (MQTT, MLflow, Airflow, API, dashboard) e verificação automática.
Cada passo traz o resultado esperado. Se algo divergir, anote o passo e copie a saída do terminal.

Tempo total: cerca de 50 minutos, a maior parte esperando o primeiro build do Docker e o experimento
de ML (passo 3).

---

## 0. Pré-requisitos

| Item | Como conferir | Observação |
|---|---|---|
| Git | `git --version` | |
| uv (gerenciador de Python) | `uv --version` | Instalação: https://docs.astral.sh/uv/getting-started/installation/ (o uv baixa o Python 3.13 sozinho) |
| Docker Desktop **aberto** | `docker version` | Docker Compose 2.20 ou mais novo (`docker compose version`). Em Settings → Resources, deixe **pelo menos 6 GB de memória** |
| **Espaço livre em disco: 30 GB ou mais** | macOS/Linux: `df -h ~` · Windows: Explorador de Arquivos | Com o disco cheio o Docker trava e corrompe os próprios dados |
| Node.js 18+ (opcional) | `node --version` | Só para os testes da interface (passo 2) |
| Compilador C (opcional) | macOS: `clang --version` · Linux: `gcc --version` · Windows: Visual Studio Build Tools ou MinGW | Só para a verificação Python × C++ (passo 3). Sem ele, tire `--verify-cpp` do comando |

Nos comandos abaixo, quando houver diferença, aparecem as duas versões: **macOS/Linux** (bash/zsh)
e **Windows** (PowerShell).

---

## 1. Baixar o projeto e preparar o Python

```bash
git clone https://github.com/jhrvo0/ChickenLittle.git
cd ChickenLittle
uv venv .venv --python 3.13
```

Instalar as dependências e ativar o ambiente:

macOS/Linux:
```bash
uv pip install --python .venv/bin/python -r requirements.txt -r requirements-mlops.lock
source .venv/bin/activate
```
Windows:
```powershell
uv pip install --python .venv\Scripts\python.exe -r requirements.txt -r requirements-mlops.lock
.\.venv\Scripts\Activate.ps1
```

O prompt passa a mostrar `(.venv)`. **Todo terminal novo** precisa entrar na pasta `ChickenLittle`
e ativar o ambiente de novo (`source .venv/bin/activate` ou `.\.venv\Scripts\Activate.ps1`); sem isso
o comando `python` não existe ou é o Python errado.

---

## 2. Testes automáticos (cerca de 2 minutos)

```bash
python -m pytest -q -p no:warnings
```
**Esperado:** só `passed` e `skipped` no resumo final, **nenhum `failed`**.

Testes da interface (se tiver Node):
```bash
node --test tests/test_lab_ui.cjs tests/test_web_ui.cjs tests/test_guide_ui.cjs tests/test_piano_ui.cjs
```
**Esperado:** `fail 0`.

---

## 3. Experimento de ML (cerca de 10 minutos)

Rodar o experimento de referência sobre o dataset versionado em `data/bootstrap/` (12 participantes
simulados): busca de hiperparâmetros na grade completa (151 combinações), validação por participante
(StratifiedGroupKFold e Leave-One-Group-Out), avaliação no teste reservado com intervalo de
confiança, MLflow local e verificação Python × C++. É o comando de
[`reports/experimento/README.md`](../reports/experimento/README.md).

```bash
python -m ml.experiment --raw-dir data/bootstrap --cohort synthetic --extended-models --learned-baseline --search grid --leave-one-group-out --verify-cpp --tracking-uri sqlite:///data/experiments/mlflow.db
```

Leva cerca de 10 minutos numa CPU. Para uma execução menor,
acrescente `--search-profile compact`: a grade cai para 49 combinações, mas os números deixam de
coincidir com a tabela do passo 3.1.

**Esperado:** no fim, `Experimento salvo em data/experiments/synthetic/<pasta>; cohort=synthetic; validação física pendente.`
Os vários `WARNING` do MLflow no meio da saída são normais.

### 3.1 Conferir os números

Guardar o nome da pasta do experimento mais recente:

macOS/Linux:
```bash
ID=$(basename "$(ls -td data/experiments/synthetic/*/ | head -1)") && echo $ID
```
Windows:
```powershell
$ID = (Get-ChildItem data/experiments/synthetic -Directory | Sort-Object LastWriteTime -Descending | Select-Object -First 1).Name; $ID
```

Mostrar o resultado (igual nos dois sistemas):
```bash
python -c "import json,sys;r='data/experiments/synthetic/'+sys.argv[1];e=json.load(open(r+'/evaluation.json',encoding='utf-8'));m=json.load(open(r+'/manifest.json',encoding='utf-8'));print('selecionado:',m['selected_model'],'| paridade C++:',(m.get('export') or {}).get('cpp_parity',{}).get('passed'));[print(f'{n:30s} F1 {v['test_f1_macro']:.3f}  IC 95% {v.get('test_f1_macro_ci95')}') for n,v in e['models'].items()]" $ID
```

**Esperado** (o experimento é determinístico; os números devem bater, salvo pequenas diferenças na
terceira casa entre sistemas operacionais; a saída usa ponto decimal):

| Modelo | F1-macro no teste | IC 95% |
|---|---|---|
| mlp_compact | **0,982** (selecionado) | 0,955 a 1,000 |
| adaboost | 0,970 | 0,934 a 0,992 |
| random_forest | 0,969 | 0,938 a 0,991 |
| logistic_regression_baseline | 0,953 (baseline) | 0,903 a 0,988 |
| decision_tree | 0,916 | 0,852 a 0,960 |
| knn | 0,903 | 0,839 a 0,946 |
| rule_baseline | 0,546 (referência) | 0,479 a 0,588 |

E `paridade C++: True` (ou `None`, se o comando rodou sem `--verify-cpp`). Os números são do
simulador, não de pessoas reais. A diferença pareada MLP − baseline no teste é de +0,029, com IC 95%
de −0,005 a 0,073: inclui zero, então o teste não separa os dois modelos.

### 3.2 Modelo para o dashboard e figuras do relatório

macOS/Linux:
```bash
mkdir -p data/models && cp data/experiments/synthetic/$ID/models/best_model.joblib data/models/
```
Windows:
```powershell
New-Item -ItemType Directory -Force data/models; Copy-Item data/experiments/synthetic/$ID/models/best_model.joblib data/models/best_model.joblib
```
Figuras (igual nos dois sistemas):
```bash
python -m ml.report_assets data/experiments/synthetic/$ID --output reports/figuras-am
```

**Esperado:** `data/models/best_model.joblib` existe e `reports/figuras-am/` tem `01_classes.png` até
`09_arquitetura.png` e `tabelas.json`.

> O `tabelas.json` aparece como modificado no `git status` porque o ID do experimento mudou. Não
> precisa commitar; para descartar: `git restore reports/figuras-am/tabelas.json`.

Relatório no formato SBC (opcional; requer `pip install -r requirements-notebook.txt` e, para o PDF,
Microsoft Word ou LibreOffice):
```bash
python -m ml.report_document --pdf
```

**Esperado:** `reports/relatorio_aprendizado_maquina.docx` e `.pdf` regravados a partir do texto em
`reports/relatorio_aprendizado_maquina.md`, no template da SBC.

---

## 4. Stack Docker (5 a 15 minutos na primeira vez)

Um único comando constrói as duas imagens do projeto e sobe tudo:

```bash
docker compose up --build -d
```

A primeira execução do DAG leva de 3 a 5 minutos (ingestão, preparação, busca de hiperparâmetros
na grade compacta, treino e registro no MLflow). Depois disso, conferir:
```bash
docker compose ps -a
```

**Esperado:**

| Serviço | Estado |
|---|---|
| `mqtt`, `postgres`, `ingest`, `mlflow`, `api`, `dashboard`, `airflow-ui` | `Up ... (healthy)` |
| `device` | `Up` (dispositivo simulado: publica uma leitura a cada 70 ms, sem parar) |
| `publisher`, `airflow` | `Exited (0)` (rodam uma vez e terminam; é o comportamento correto) |
| `airflow-init` | `Exited (0)` |

O `airflow-ui` só sobe depois que a primeira execução do DAG termina. A partir daí o agendador
repete o DAG a cada 15 minutos; sem dados novos, ele para depois da preparação.

Se algum serviço não estiver assim: `docker compose logs <serviço>`.

---

## 5. Verificação automática da stack (alguns minutos)

```bash
python ops/mlops/verify_stack.py --faults
```

**Esperado:** 26 checks com `"status": "passed"` e o status final `passed`. O teste confere o
modelo publicado pelo Airflow, os experimentos no MLflow, a inferência por HTTP, as leituras do
dispositivo simulado chegando à API, os dados gravados no PostgreSQL e o monitoramento dos
serviços. Depois derruba e reinicia serviços de propósito, inclusive o banco (tolerância a
falhas); é normal ver containers reiniciando.

No Windows o script usa o Docker Desktop quando o comando `docker` existe. Para a bancada com
Docker dentro do WSL, passe `--docker wsl --compose-file /mnt/<caminho>/docker-compose.yml`.

---

## 6. Conferir no navegador

Use sempre `127.0.0.1`, **nunca `localhost`** (o dashboard recusa `localhost` por segurança).

| Endereço | O que conferir |
|---|---|
| http://127.0.0.1:8767/ | O dashboard abre (modo DEMO). Em **Motion Intelligence**, os sinais se mexem |
| http://127.0.0.1:8767/#intelligence/ops | **Motion Intelligence → Operação**: os 6 serviços no ar, o gráfico das leituras do dispositivo da stack andando com a classe prevista em cada janela, leituras por segundo, acerto em sessões novas e o caminho dos dados até o modelo em produção |
| http://127.0.0.1:8767/#intelligence/inference | **Inferências**: acerto por janela em sessões novas e em sessões do treino, e a linha do tempo da sessão escolhida no histórico |
| http://127.0.0.1:8767/#intelligence/models | **Modelos e experimentos**: comparação dos modelos e as 49 combinações do Grid Search na grade compacta (a do retreino do Airflow) |
| http://127.0.0.1:5000/ | MLflow: experimentos `MotionLab-demo-baseline`, `MotionLab-demo` e `MotionLab-demo-hiperparametros`, com runs, e o modelo `motionlab-gesture-classifier` no Model Registry, com o alias `producao` |
| http://127.0.0.1:8080/ | Airflow, sem login: o DAG `motionlab_experiment` está ativo, com agenda de 15 minutos. Na execução que treinou, as 6 tarefas (`configuration`, `ingest`, `prepare`, `new_data`, `train`, `publish`) ficam em verde; nas execuções sem dados novos, `train` e `publish` aparecem como puladas |
| http://127.0.0.1:8768/v1/status | API: JSON com o modelo publicado e o hash |
| http://127.0.0.1:8768/v1/monitor | Monitoramento: estado de cada serviço, leituras por segundo do dispositivo, inferências e último treino |
| http://127.0.0.1:8768/v1/telemetry | Leituras mais recentes do dispositivo simulado; atualize a página e os valores mudam |

A interface do Airflow dispensa senha porque só é publicada em `127.0.0.1`.

O banco de dados não publica porta no host. Para consultar o que chegou por MQTT:
```bash
docker compose exec postgres psql -U motionlab -d motionlab -c "select count(*) as leituras, max(received_at) as ultima from samples"
docker compose exec postgres psql -U motionlab -d motionlab -c "select session_id, participant_id, samples, received_at from labelled_sessions order by received_at desc limit 5"
```
**Esperado:** o número de leituras cresce a cada consulta (cerca de 14 por segundo), e as sessões
rotuladas publicadas por MQTT aparecem na segunda. Os bancos `airflow` e `mlflow`, no mesmo servidor,
guardam os metadados do Airflow e os experimentos do MLflow.

> **macOS:** se o MLflow (porta 5000) não abrir, desligue o Receptor AirPlay em Ajustes do Sistema →
> Geral → AirDrop e Handoff.

---

## 7. Dados novos pelo MQTT e inferência automática

Publicar novas sessões rotuladas (simulando o sistema embarcado):
```bash
docker compose run --rm publisher
```
```bash
docker compose logs --tail 20 ingest
```

**Esperado:** nos logs, as sessões recebidas, validadas e gravadas, com recibo. Em seguida, no
dashboard http://127.0.0.1:8767/ → **Motion Intelligence → Inferências**, essas sessões aparecem
com a previsão feita pela API, sem ninguém chamar a API manualmente.

Na próxima execução agendada do DAG (até 15 minutos), a ingestão encontra as sessões novas, gera
outro snapshot e o modelo é treinado e publicado de novo. Para não esperar, dispare o DAG pela
interface do Airflow (botão **Trigger**).

---

## 8. Dashboard local com "ML no host" (sem placa)

Num terminal novo (entre na pasta e ative o ambiente):
```bash
python -m terminal.web --port 8790 --demo --ml-api-url http://127.0.0.1:8768
```

Abra http://127.0.0.1:8790/, clique em **Demo** e, no seletor **Fonte**, alterne entre **Regras** e
**ML no host**.

**Esperado:** os gestos (APPROACH, RETREAT, HOLD) aparecem com a confiança nas duas fontes. Se
"ML no host" estiver indisponível, falta o `data/models/best_model.joblib` (passo 3.2).

Com a ESP32 conectada, rode o mesmo comando sem `--demo` e clique em **Conectar**. Feche antes
qualquer outro programa que use a porta serial.

---

## 9. Desligar sem apagar dados

```bash
docker compose down
```
Nunca use `-v` (apaga os volumes). No terminal do dashboard do passo 8: `Ctrl+C`.

---

## Problemas comuns

| Sintoma | Causa e solução |
|---|---|
| `zsh: command not found: python` | Ambiente não ativado: `source .venv/bin/activate` (Windows: `.\.venv\Scripts\Activate.ps1`) |
| `no such file or directory: ID` | Digitou `<ID>` literalmente. Use a variável `$ID` do passo 3.1 ou o nome real da pasta |
| `image "motionlab-runtime:phase-c": already exists` ou `pull access denied for motionlab-airflow` | Acontecia em versões antigas do repositório. Atualize com `git pull`; se persistir, rode `docker compose build api airflow` e repita o `up` |
| `airflow` em `Exited (2)` com `pipefail: invalid option name` | Clone antigo feito no Windows, com script em CRLF. Atualize o repositório: o comando agora fica no próprio Compose |
| `airflow` em `Exited (1)` com `Permission denied: '/workspace/data/pipeline/snapshots'` | Versão antiga da stack no Windows ou no Linux. Atualize o repositório e suba de novo: o `airflow-init` ajusta as permissões das pastas |
| `input/output error` em `/var/lib/desktop-containerd/...` ou build parado sem progresso | Disco cheio. Libere 30 GB ou mais, depois Docker Desktop → Troubleshoot → **Clean / Purge data** e refaça o passo 4 |
| `Bind for 127.0.0.1:8080 failed: port is already allocated` (ou 5000, ou 1883) | Outro programa usa a porta. Escolha outra com `MOTIONLAB_AIRFLOW_PORT`, `MOTIONLAB_MLFLOW_PORT` ou `MOTIONLAB_MQTT_PORT`. macOS/Linux: `MOTIONLAB_AIRFLOW_PORT=8081 docker compose up -d`. Windows: `$env:MOTIONLAB_AIRFLOW_PORT=8081; docker compose up -d`. No verificador, informe o endereço novo: `--airflow http://127.0.0.1:8081` (ou `--mlflow`, `--mqtt-port`) |
| Página "Use o endereço local informado" | Abriu por `localhost`; troque por `127.0.0.1` |
| MLflow não abre no Mac | Receptor AirPlay ocupando a porta 5000 (ver passo 6), ou suba com `MOTIONLAB_MLFLOW_PORT=5001` e abra http://127.0.0.1:5001/ |
| `airflow` em `Exited (1)` | `docker compose logs airflow`; em geral falta memória para o Docker (Settings → Resources) |
| Paridade C++ falhou ou não rodou | Falta compilador C; rode o experimento sem `--verify-cpp` |
