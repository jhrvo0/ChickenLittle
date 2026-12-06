# MotionLab

### Sistema de Interação Gestual com ESP32 e Aprendizado de Máquina

O MotionLab é um sistema embarcado e uma interface local para experimentar interações por gestos. Uma ESP32 coleta distância e presença; o notebook recebe as leituras, reconhece padrões e apresenta controles, experimentos visuais, música e informações sobre os modelos.

O protótipo combina um sensor ultrassônico HC-SR04 e um sensor infravermelho TCRT5000 para transformar a aproximação da mão em interações com a interface MotionLab. O notebook recebe as leituras por USB e usa regras ou modelos de aprendizado de máquina para reconhecer gestos. Uma conexão opcional por Wi-Fi e MQTT foi exercitada com a placa; após ajustes, um teste curto no ritmo padrão não apresentou novos descartes.

O projeto investiga como transformar sinais de sensores simples em comandos úteis, separando a implementação de software da evidência necessária para avaliar seu desempenho com pessoas e hardware real. Surgiu como ChickenLittle, evoluiu para MotionPet e mantém a experiência anterior em `/legacy/`.

> **Avaliação:** o [índice da entrega](docs/indice_entrega.md) reúne o que foi feito em Sistemas Embarcados e em Aprendizado de Máquina, com links para código, evidências e o roteiro de demonstração.

## Demonstração

Execute a interface em modo de demonstração e abra [127.0.0.1:8767](http://127.0.0.1:8767/). A origem DEMO usa dados simulados e é identificada na interface.

```powershell
.\.venv\Scripts\python.exe -m terminal.web --demo
```

### Montagem física

![Montagem física com ESP32, protoboards e sensores](docs/fotos-bancada/montagem-geral.jpg)

Foto fornecida pelo grupo: ESP32, duas protoboards, HC-SR04 e TCRT5000. Outras vistas mostram as [placas e o divisor](docs/fotos-bancada/placas-e-divisor.jpg), o [detalhe do divisor](docs/fotos-bancada/detalhe-divisor.jpg) e a [ESP32](docs/fotos-bancada/detalhe-esp32.jpg). As fotos documentam a montagem, mas não comprovam todas as conexões ou a operação elétrica.

### Interface em demonstração

![Motion Intelligence com sinais simulados](docs/capturas-motionlab/02-sinais-demo.jpg)

As capturas mostram [Início](docs/capturas-motionlab/01-inicio-demo.jpg), [sinais ao vivo](docs/capturas-motionlab/02-sinais-demo.jpg) e [Motion Canvas](docs/capturas-motionlab/03-canvas-demo.jpg), executados em modo **DEMO** com dados simulados. A origem está identificada nas telas.

## Funcionalidades

- **Motion Control:** perfis associam gestos a ações internas ou a teclas de um catálogo limitado. Ações no sistema começam desativadas e dependem de habilitação explícita.
- **Motion Canvas e Air Music:** animações e sons respondem à distância; o sensor IR também oferece interações discretas.
- **Air Music · Piano:** teclas de 3 cm marcadas na mesa (Dó, Ré, Mi…); cada tecla toca uma vez, com histerese nas bordas e calibração na interface. Veja [modo Piano e calibração](docs/motionlab_air_music_piano.md).
- **Air Slides:** apresentação integrada ou envio de teclas para a janela em foco.
- **Motion Intelligence:** sinais, comparação de reconhecedores, coleta e resultados de inferência e avaliação, com indicação de origem e disponibilidade.

As regras são a fonte padrão dos gestos. O modelo no host e o TinyML embarcado são selecionáveis. O TinyML gravado no firmware foi treinado no simulador; o modelo do host usa a MLP do experimento com dados reais de seis pessoas ([reports/experimento_real/](reports/experimento_real/README.md)), que fica em `data/models/`, fora do Git. A experiência legada inclui o pet e o jogo Pet Launch.

## Arquitetura

```text
HC-SR04 + TCRT5000
        │
        ▼
ESP32 / FreeRTOS ── USB · JSON Lines v1 ──► aplicação local ──► MotionLab no navegador
        │                                      │
        ├── TinyML                             └── regras / ML no host
        └── Wi-Fi · MQTT opcional ──► ingestão e API de inferência

simulação ──► MQTT ──► persistência ──► Airflow ──► experimento / MLflow ──► API
```

O caminho serial é a interface local da bancada. O transporte IoT opcional foi exercitado com a ESP32 por Wi-Fi e MQTT/TLS até a persistência das amostras, com limites registrados no [ensaio de bancada](docs/motionlab_bancada_iot_2026-11-12.md). O fluxo inferior foi demonstrado com dados simulados, incluindo o DAG real do Airflow, executado na subida da stack e pelo agendador a cada 15 minutos ([verificação de 01/12](docs/evidencias/am-2026-12-01/README.md)). O desempenho físico dos gestos não é comprovado por essa demonstração. Consulte a [arquitetura](docs/motionlab_arquitetura.md), a [Fase C](docs/motionlab_fase_c.md) e a [Fase E](docs/motionlab_fase_e.md).

## Hardware

A montagem atual usa ESP32 DevKit, HC-SR04, TCRT5000, resistores, protoboards e conexão USB. O ECHO de 5 V do HC-SR04 chega à ESP32 por um divisor resistivo; o TCRT5000 opera em 3,3 V. O LCD usado em versões anteriores está fora da montagem. As leituras simultâneas dos dois sensores foram relatadas na bancada, sem medições de precisão ou validação física completa.

Consulte as [ligações vigentes](docs/bench_verified_wiring.md), o [diagrama Wokwi atual](hardware/wokwi/montagem_atual/diagram.json) e as [restrições elétricas](docs/hardware_safety.md) antes de alterar a montagem.

## Tecnologias

Firmware em C++ com Arduino, FreeRTOS e PlatformIO; aplicação local em Python, HTML, CSS e JavaScript; processamento e modelos com NumPy e scikit-learn; MQTT, Airflow e MLflow na infraestrutura de experimentos. O navegador usa Canvas 2D e Web Audio para as experiências interativas.

## Instalação e execução

Os exemplos usam PowerShell no Windows, Python 3.11 ou superior e `uv`. Crie um ambiente virtual e instale as dependências do projeto; para experimentos de ML/MLOps, instale também as dependências descritas no [ambiente de ML/MLOps](docs/motionlab_mlops.md#ambiente-local-reproduzível).

```powershell
uv venv .venv --python 3.13
uv pip install --python .venv/Scripts/python.exe -r requirements.txt
.\.venv\Scripts\python.exe -m terminal.web --demo
```

Abra [http://127.0.0.1:8767/](http://127.0.0.1:8767/) e escolha DEMO. Para usar a placa, inicie sem `--demo`, selecione a porta serial na interface e mantenha apenas um programa conectado a ela. A interface anterior está em [127.0.0.1:8767/legacy/](http://127.0.0.1:8767/legacy/).

## Execução completa com Docker

Um único comando, na raiz do repositório, sobe broker MQTT, sistema embarcado simulado, ingestão, banco de dados (PostgreSQL), Airflow, MLflow, API de inferência e dashboard:

```powershell
docker compose up --build
```

Dashboard em [127.0.0.1:8767](http://127.0.0.1:8767/), API em [127.0.0.1:8768](http://127.0.0.1:8768/health), MLflow em [127.0.0.1:5000](http://127.0.0.1:5000/) e Airflow em [127.0.0.1:8080](http://127.0.0.1:8080/), sem login. O dispositivo simulado publica uma leitura a cada 70 ms por MQTT, sem parar, e o consumidor grava no PostgreSQL tudo o que chega. O DAG `motionlab_experiment` roda na subida e depois a cada 15 minutos: lê do banco as sessões recebidas por MQTT, junta com o dataset bootstrap, prepara os dados e, quando há dados novos, treina, registra no MLflow e publica o modelo para a API. A correspondência entre a especificação de Aprendizado de Máquina e o repositório está em [docs/aprendizado_maquina.md](docs/aprendizado_maquina.md).

## Treinamento e avaliação

O experimento separa grupos de desenvolvimento e teste, compara modelos e registra origem, configuração e artefatos. Há duas coortes versionadas: a **simulada** (`data/bootstrap/`), em que o protocolo foi desenvolvido, e a **real** (`data/real/`), com 18.505 leituras de seis pessoas gravadas com a ESP32. Após instalar as dependências de ML/MLOps:

```powershell
# coorte real (cerca de 11 minutos): experimento, comparativo simulado × real × misto, robustez, figuras e inferências
.\.venv\Scripts\python.exe -m ml.experiment --raw-dir data/real --cohort real --extended-models --learned-baseline --search grid --leave-one-group-out --refit-development --verify-cpp --tracking-uri sqlite:///data/experiments/mlflow.db
.\.venv\Scripts\python.exe -m ml.sim2real --real-dir data/real --synthetic-dir data/bootstrap --training-from reports/experimento_real/manifest.json --tune compact --workers 4 --output reports/experimento_real/sim2real.json
.\.venv\Scripts\python.exe -m ml.robustness --output reports/experimento_real/robustez.json

# coorte simulada
.\.venv\Scripts\python.exe -m ml.experiment --raw-dir data/bootstrap --cohort synthetic --extended-models --learned-baseline --search grid --leave-one-group-out --verify-cpp --tracking-uri sqlite:///data/experiments/mlflow.db
```

As opções comparam árvore de decisão, Random Forest, MLP, KNN e AdaBoost com o baseline de regressão logística e com as regras, fazem Grid Search de hiperparâmetros com validação agrupada por participante e rodam LeaveOneGroupOut. A grade completa tem 194 combinações e é o padrão; `--search-profile compact` usa a grade reduzida do retreino do Airflow (49 combinações). O experimento simulado de referência do relatório foi executado no commit `b3cacfb`, com a grade da época (151 combinações); para reproduzi-lo exatamente, use aquele commit. Sem compilador C, retire `--verify-cpp`. Os resultados ficam em `data/experiments/`, ignorado pelo Git; os registros versionados estão em [reports/experimento_real/](reports/experimento_real/README.md) e [reports/experimento/](reports/experimento/README.md). Requisitos, resultados e limites metodológicos estão em [docs/aprendizado_maquina.md](docs/aprendizado_maquina.md); as dependências adicionais, no [ambiente de ML/MLOps](docs/motionlab_mlops.md#ambiente-local-reproduzível).

Com dados reais, a MLP que cabe na ESP32 obteve F1-macro de 0,841 numa pessoa nunca vista (0,818 ± 0,021 em dez sementes), e treinar só com o simulado rende menos que regras fixas. A coleta real exige autorização dos participantes e identificação só por código.

## Testes e reprodutibilidade

A suíte Python completa também cobre MQTT, provisionamento do broker, MLflow e Airflow; instale as dependências de ML/MLOps antes de rodá-la (só com `requirements.txt` a coleta falha por falta de `cryptography`).

```powershell
uv pip install --python .venv/Scripts/python.exe -r requirements-mlops.lock
.\.venv\Scripts\python.exe -m pytest -q
node --test tests/test_lab_ui.cjs tests/test_web_ui.cjs tests/test_guide_ui.cjs tests/test_piano_ui.cjs
.\.venv\Scripts\python.exe -m platformio run -d firmware
```

O build requer PlatformIO no ambiente virtual (`python -m pip install platformio`); a versão da plataforma está fixada em `firmware/platformio.ini`, porque o transporte MQTT não compila com o Arduino-ESP32 3.x. Testes automatizados e build verificam o software, não substituem ensaios com a placa. A [auditoria da Fase C](docs/motionlab_fase_c.md) descreve a reprodução da integração simulada e os artefatos locais; a stack completa usa Docker e demanda mais recursos.

## Estado e limites

- A interface e os fluxos de software estão implementados. O desempenho com participantes foi medido offline, na coorte real de seis pessoas; o estabilizador de eventos foi recalibrado offline com dados reais (`python -m ml.stabilizer_calibration`), mas o runtime ainda usa a configuração original; a latência e a memória do modelo na própria ESP32 e ensaios longos do fluxo IoT permanecem pendentes.
- O LCD não faz parte da montagem atual. O firmware só inicializa o barramento I2C (GPIO21/GPIO22) e a animação de boot quando compilado com `MOTIONLAB_LCD_HW_ENABLED=1`; o padrão é 0. Sem LCD, a tarefa do LCD também não é criada: o quadro 20×4 da interface antiga sai da tarefa serial, só quando é enviado.
- O firmware compila do zero com a plataforma fixada em `firmware/platformio.ini` (Espressif 32 7.0.1, Arduino-ESP32 2.0.17), nos ambientes `esp32dev` e `esp32dev-iot-example` ([build de 01/12/2026](docs/evidencias/embarcados-2026-12-01/README.md)). O modelo embarcado é a MLP 32×16 do experimento de referência anterior (`20261201T043111_071657c0`); a MLP escolhida no experimento com dados reais (`20261203T185532_747c47b8`, 32×16, treinada com pessoas reais) ainda não foi embarcada. Latência, memória livre e folga das pilhas na placa ainda não foram medidas.
- O envio Wi-Fi/MQTT exige uma configuração local (`firmware/communication/iot_config.local.h`, ignorada pelo Git). Com certificado da CA configurado, a conexão usa TLS; sem certificado, o envio fica desativado, a menos que `MOTIONLAB_ALLOW_INSECURE_LAN` seja habilitado explicitamente para usar TCP sem criptografia em rede local restrita. Um clone limpo compila sem Wi-Fi/MQTT ativo.
- Áudio, envio real de teclas e controle de apresentações externas precisam de validação manual no ambiente de uso.
- Modelos, sessões e resultados locais são ignorados pelo Git; um clone pode não ter o modelo necessário para a fonte ML no host.
- A avaliação exploratória da interface não equivale ao teste reservado de um experimento. Métricas sintéticas e dados reais devem permanecer identificados separadamente.

## Organização

| Caminho | Conteúdo |
|---|---|
| [terminal/](terminal/) | Aplicação Python, interface web e experiência legada |
| [firmware/](firmware/) | Firmware ESP32 e configuração PlatformIO |
| [hardware/](hardware/) | Netlists, diagramas, Wokwi e guias de montagem |
| [ml/](ml/) · [simulator/](simulator/) | Pipeline de gestos e aquisição simulada |
| [ops/](ops/) · [notebooks/](notebooks/) | Infraestrutura de experimentos e notebooks de EDA e de modelagem |
| [tests/](tests/) · [docs/](docs/README.md) | Testes, documentação e registros de validação |
| [teste-hcsr04/](teste-hcsr04/) · [teste-lcd/](teste-lcd/) · [teste-i2c-scan/](teste-i2c-scan/) | Projetos e registros de bancada, alguns históricos |

Os pontos de entrada [applications/](applications/), [esp32-esp8266/](esp32-esp8266/) e [schematics/](schematics/) mapeiam os nomes do modelo acadêmico para os diretórios funcionais. São índices, sem cópias do código; a aceitação dessa organização deve ser confirmada com os professores.

## Equipe e documentação

**Grupo 5** · Representante: **João Henrique R. V. de Oliveira**.

| Integrante | GitHub | Responsabilidade atribuída |
|---|---|---|
| João Henrique R. V. de Oliveira | [@jhrvo0](https://github.com/jhrvo0) | Representação e coordenação do projeto |
| Antônio Jose Paes de Andrade Junior | [@AntonioPaess](https://github.com/AntonioPaess) | Hardware, sensores e montagem |
| Marco Antônio Maciel | [@oMarcoMaciel](https://github.com/oMarcoMaciel) | Aprendizado de máquina e avaliação dos modelos |
| Jorge Dias | [@Jorgedias96](https://github.com/Jorgedias96) | Interface e experiências interativas |
| João Pedro Rodrigues | [@Joaopdornelas](https://github.com/Joaopdornelas) | Comunicação e integração Wi-Fi/MQTT (só Sistemas Embarcados) |

As responsabilidades acima são a divisão de trabalho proposta para o grupo, e não uma declaração de contribuições já realizadas.

**Página do projeto (Google Sites):** <https://sites.google.com/view/motionlab-grupo5>

Comece pelo [índice da documentação](docs/README.md). Antes de publicação, consulte as [pendências de organização e segurança](docs/publicacao.md).

**Aprendizado de Máquina:** [requisitos, comandos e resultados](docs/aprendizado_maquina.md) e relatório SBC ([PDF](reports/relatorio_aprendizado_maquina.pdf), [editável](reports/relatorio_aprendizado_maquina.docx), [texto](reports/relatorio_aprendizado_maquina.md)). Duas coortes: a simulada (`data/bootstrap/`) e a real, de seis pessoas gravadas com a ESP32 (`data/real/`); com dados reais, a MLP que cabe na placa obteve F1-macro de 0,841 em uma pessoa nunca vista, e treinar só com o simulado rende o mesmo que regras fixas ([`reports/experimento_real/`](reports/experimento_real/README.md), [notebook 03](notebooks/03_dados_reais.ipynb)). O grupo não cursa Projeto 6; por isso o dashboard não traz métricas daquela disciplina, e os indicadores são os da própria solução.
