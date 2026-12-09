# Sistemas Embarcados: requisitos × repositório

> **Rascunho de 01/12/2026, ainda sem o enunciado.** O PDF do enunciado de Sistemas Embarcados não está no repositório. Esta matriz foi montada com o que o repositório registra dele: os oito pontos do [modelo do checkpoint](academico/checkpoint_2026-11-12/01_checklist_campos.md) e as notas sobre IPv6, nuvem e pastas em [`03_arquitetura_mqtt.md`](academico/checkpoint_2026-11-12/03_arquitetura_mqtt.md) e [`05_pendencias_validacao.md`](academico/checkpoint_2026-11-12/05_pendencias_validacao.md). Cada linha precisa ser conferida no PDF, e requisitos que só aparecem lá ainda não estão aqui.

Prazos registrados no repositório, a confirmar: documentação final até **03/12/2026, 23h59**; apresentação em **12/12/2026**.

Situação: **atendido** (há implementação e evidência), **parcial** (existe, com limite declarado) e **pendente** (falta implementação ou evidência). "Medido" significa medido na placa, com data; build, testes e simulação não contam como medição física.

## Como verificar

| O quê | Comando (raiz do repositório, ambiente virtual ativo) |
|---|---|
| Testes da parte embarcada | `python -m pytest -q -k "firmware or iot or protocol or serial or bench or lcd or echo or hardware or wokwi"` |
| Build do firmware, só USB | `python -m platformio run -d firmware -e esp32dev` |
| Build do caminho Wi-Fi/MQTT com valores de exemplo, sem conectar | `python -m platformio run -d firmware -e esp32dev-iot-example` |
| Portas seriais e diagnóstico da placa | `python -m terminal.bench ports` e `python -m terminal.bench diag --serial-port <porta>` |
| Dashboard | `python -m terminal.web` e abrir <http://127.0.0.1:8767> |

## Matriz de requisitos

| Requisito (ponto avaliado) | Onde está | Situação |
|---|---|---|
| **1. Sensores** | HC-SR04 (TRIG no GPIO5; ECHO pelo divisor de 1 kΩ / 1 kΩ + 300 Ω até o GPIO34) e TCRT5000 (DO no GPIO35, 3,3 V): [`firmware/main/pinout_config.h`](../firmware/main/pinout_config.h), [ligações verificadas](bench_verified_wiring.md), [segurança elétrica](hardware_safety.md), [driver](../firmware/sensors/sensors_driver.cpp) | Atendido. Leitura conjunta relatada em bancada; tensão no divisor (2,83 V) é cálculo, não medição |
| **1. Atuadores** | Não há atuador na montagem; os gestos acionam música, desenho e slides no computador. [Plano de LED comandado pelo dashboard](plano_atuador_led.md), para aprovação | **Pendente / dúvida** para os professores |
| **2. Circuito: esquemático** | [`docs/figuras/circuito.png`](figuras/circuito.png), [netlist](../hardware/netlist/motionpet_atual_sem_lcd.json), [Wokwi](../hardware/wokwi/montagem_atual/diagram.json), [`schematics/`](../schematics/README.md) | Atendido |
| **2. Circuito: foto** | [`docs/fotos-bancada/`](fotos-bancada/) (montagem geral, ESP32, divisor, placas) | Atendido |
| **3. Código: firmware** | [`firmware/`](../firmware/): FreeRTOS com 4 tarefas no núcleo 1 (a do LCD só com LCD físico) e a de rede no núcleo 0, protocolo USB, TinyML, Wi-Fi/MQTT com TLS ([arquitetura](../firmware/main/README.md)) | Atendido em software: compila do zero com a plataforma fixada ([build de 01/12](evidencias/embarcados-2026-12-01/README.md)). A versão atual ainda não foi gravada nem medida na placa |
| **3. Código: back-end** | [`terminal/`](../terminal/) (servidor local, sessão, MotionEngine), [`ml/`](../ml/) (ingestão MQTT, API), [`ops/iot/`](../ops/iot/) (broker) | Atendido |
| **3. Código: front-end** | [`terminal/web/static/`](../terminal/web/static/) | Atendido |
| **4. Fluxo de comunicação (tópicos MQTT)** | [Contrato MQTT v1](mqtt_iot_v1.md), [protocolo USB](protocol.md), [índice, seção 2.3](indice_entrega.md#23-comunicação-e-infraestrutura) | Atendido. Medido em 12/11: 432 amostras em 30 s a 70 ms, sem descartes na janela, e reconexão após reinício do broker ([relato](motionlab_bancada_iot_2026-11-12.md)) |
| **4. Robustez da comunicação** | Fila de 32 amostras com descarte da nova, QoS 1, backoff de 1 a 60 s ([`iot_transport.cpp`](../firmware/communication/iot_transport.cpp)) | **Parcial.** Ensaios de 10 min, quedas de broker e Wi-Fi e reinício da placa não feitos; efeito da tarefa de rede no núcleo 0 não medido |
| **5. Infraestrutura: broker** | Broker da rede local com TLS, senha e ACL ([`ops/iot/`](../ops/iot/), [procedimento](motionlab_fase_e.md)); broker da stack Docker em `127.0.0.1:1883` | Atendido |
| **5. Infraestrutura: nuvem** | Nenhum serviço de nuvem em uso; tudo roda no notebook. O enunciado cita AWS como opção, segundo o registro do checkpoint | **Dúvida** para os professores |
| **5. Funcionamento em IPv6** | O projeto usa IPv4. Demonstração MQTT/TLS em IPv6 entre processos no notebook: `python ops/iot/ipv6_demo.py --out <arquivo>` ([script](../ops/iot/ipv6_demo.py)), testada só em IPv4 | **Pendente / dúvida**: falta rodar no notebook com IPv6 e confirmar com os professores se é obrigatório ou bônus |
| **6. Git: repositório público** | <https://github.com/jhrvo0/ChickenLittle> | Atendido |
| **6. Git: commits de todos** | `git shortlog -sn --all` em 01/12/2026: commits de 4 dos 5 integrantes | **Pendente**: falta o integrante responsável pela comunicação Wi-Fi/MQTT |
| **6. Git: README e `/docs`** | [`README.md`](../README.md), [`docs/`](README.md), [índice da entrega](indice_entrega.md) | Atendido |
| **6. Git: `/applications`, `/esp32-esp8266`, `/schematics`** | Pastas com um README que aponta para `terminal/`, `ml/`, `firmware/` e `hardware/` | **Parcial / dúvida**: os nomes existem, mas o código está nas pastas reais |
| **7. Dashboard em tempo real** | Sinais ao vivo pela USB (Motion Intelligence); na stack Docker, o nível Operação mostra as leituras do dispositivo simulado recebidas por MQTT | Atendido pela USB. Placa física no nível Operação: **pendente** (ponte entre brokers, a combinar com o grupo) |
| **7. Dashboard envia comandos aos atuadores** | Comandos existem para o firmware pela USB (por exemplo `PERIOD`, `DIAG`), mas não há atuador | **Pendente / dúvida** (ver atuadores) |
| **8. Protótipo** | A própria interface funcional; [capturas](capturas-motionlab/) em modo DEMO | Atendido; capturas com a placa como fonte ainda não feitas |
| **Desempenho do modelo na placa** | Comando `DIAG` (`inf_us`, `max_inf_us`, `heap`, `min_heap`, `hwm_*`), monitor `python -m terminal.bench monitor` e [roteiro de bancada](roteiro_bancada_embarcados.md) | **Pendente**: nunca medido. O modelo atual é a MLP do experimento de referência, trocada em 01/12 |
| **Documentação final (relatório SBC)** | [`Projeto_Embarcados_Grupo5.pdf`](Projeto_Embarcados_Grupo5.pdf) | **Atendido**: 03/12, template LaTeX oficial da SBC (fonte em `relatorio_embarcados/`), com medições na placa, ensaio longo de MQTT e demonstração IPv6 |
| **Apresentação** | Roteiro em [`indice_entrega.md`, seção 4](indice_entrega.md#4-roteiro-de-demonstração-cerca-de-10-minutos) | Pendente (12/12) |

## Dúvidas para os professores

1. **IPv6:** é obrigatório para o funcionamento ou só um extra com bônus? Se for obrigatório, basta MQTT em IPv6 entre processos no notebook, ou precisa incluir a placa?
2. **Atuador:** o projeto precisa de um atuador físico comandado pelo dashboard? As ações no computador (música, desenho, slides) contam?
3. **Pastas:** `/applications`, `/esp32-esp8266` e `/schematics` com README que aponta para as pastas reais são aceitas, ou o código precisa estar dentro delas?
4. **Nuvem:** a infraestrutura local (broker com TLS na rede local e stack Docker no notebook) atende, ou é preciso um serviço de nuvem?
5. **Relatório:** o formato SBC em PDF atende à documentação final de 03/12? Há limite de páginas?
6. **Datas:** documentação até 03/12/2026 às 23h59 e apresentação em 12/12/2026 continuam valendo?
