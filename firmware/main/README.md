# Arquitetura de Firmware e Tarefas FreeRTOS — MotionLab

Este documento descreve a arquitetura multitarefa FreeRTOS implementada em `firmware/main/main.cpp` e `firmware/communication/iot_transport.cpp` para o `ESP-WROOM-32` (`ESP-IDF v4.4` / `framework-arduinoespressif32 @ 3.20017`, Arduino-ESP32 2.0.17). A versão da plataforma está fixada em `firmware/platformio.ini` (`platformio/espressif32 @ 7.0.1`): o transporte MQTT usa a configuração do ESP-MQTT do IDF 4.4 e não compila com o Arduino-ESP32 3.x. Último build verificado: [01/12/2026](../../docs/evidencias/embarcados-2026-12-01/README.md).

Nomes como `TaskPetDomain`, `pet_*` e `MOTIONPET_*` vêm do projeto anterior (MotionPet) e foram mantidos no código; a lógica do pet continua rodando, mas a aplicação atual é o MotionLab.

## Extensão IoT da Fase E (somente software, 11/11/2026)

`communication/iot_core.*` implementa a fila fixa de 32 amostras, serialização e máquina de estados testáveis em host. `communication/iot_transport.*` adapta esse núcleo ao Wi-Fi STA e ESP-MQTT já fornecidos pelo SDK; não há dependência externa nova. A aquisição mantém TinyML e USB e apenas copia a mesma leitura para a fila IoT, sem esperar pela rede. O timestamp de aquisição é estendido para 64 bits, incluindo rollover de 32 bits do protocolo USB. O estado de habilitação do IR é aplicado uma vez por ciclo; MQTT distingue IR desabilitado por `valid_ir=false`.

A sexta tarefa `MotionIoT` roda no núcleo 0 (`PRO_CPU_NUM`, junto da pilha Wi-Fi), tem prioridade 1, stack estática de **4096 bytes** e período de 20 ms. A tarefa interna ESP-MQTT usa stack de 6144 bytes e buffers RX/TX de 1024 bytes; o SDK aloca heap limitado para cliente, TCP/Wi-Fi/TLS e uma publicação QoS 1 pendente. Há no máximo uma mensagem no outbox: ela só sai da fila da aplicação após PUBACK. Falha ou timeout destrói o cliente antes de repetir a mesma identidade/conteúdo. PUBACK confirma recepção pelo broker, não gravação pelo consumidor. A fila usa **descarte da amostra nova** quando cheia, preservando a mensagem pendente; sequência avança mesmo no descarte e `dropped_total` é capturado de forma imutável por mensagem. Reiniciar/desenergizar perde o buffer volátil.

Wi-Fi e broker têm backoff de 1–60 s e timeout de 10 s, executados somente na tarefa de rede. TLS valida CA e hostname; `clock_wait` aguarda hora civil SNTP válida antes do handshake, sem alterar os timestamps monotônicos do payload. TCP sem TLS exige opt-in local explícito. Sem SSID, host, senha MQTT e configuração de segurança, a rede permanece `disabled` e USB/TinyML continuam disponíveis. Identidade e sessão aparecem mesmo nesse estado.

Copiar `communication/iot_config.example.h` para `communication/iot_config.local.h` somente no procedimento físico posterior, preenchendo valores privados fora do Git. O ambiente `esp32dev-iot-example` compila o caminho configurado TLS usando apenas placeholders e ignora o header local. Comandos de build não gravam nem acessam a placa:

```powershell
.\.venv\Scripts\python.exe -m platformio run -d firmware -e esp32dev
.\.venv\Scripts\python.exe -m platformio run -d firmware -e esp32dev-iot-example
```

No Linux ou macOS: `python -m platformio run -d firmware -e <ambiente>`, com o ambiente virtual ativo.

`IOT_DIAG` (curto ou `pet_command` JSONL) devolve estado, IDs, ocupação, descartes, PUBACKs, reconexões, erros de publicação e high-water mark em um `ack` v1. Não imprime credenciais nem texto fora do JSONL. O `DIAG` original é preservado. Contrato completo e procedimento físico: `docs/motionlab_fase_e.md` (raiz do projeto). Build e mocks não são validação física de RF, sensores, heap ou latência.

Montagem atual, sem LCD: [ligações verificadas](../../docs/bench_verified_wiring.md). O LCD foi retirado em 10/11/2026; com `MOTIONLAB_LCD_HW_ENABLED=0` (padrão, em `pinout_config.h`) o firmware não inicializa o I²C, não toca a animação de boot e não escreve no barramento. O [guia com LCD](../../docs/bench_assembly_guide.md) fica como histórico. O potenciômetro também saiu da montagem (`DEFAULT_POT_ENABLED=false`, GPIO36 não é lido).

---

## 1. Topologia: tarefas de aplicação no núcleo 1 e a tarefa de rede no núcleo 0

As **4 tarefas de aplicação** (5 com LCD físico) ficam fixadas em `APP_CPU_NUM` (núcleo 1) e se comunicam por **filas FreeRTOS de tamanho fixo** e por um mutex de curta duração (`g_state_mutex`). Filas e mutex são criados uma vez no `setup()` (`xQueueCreate`); se qualquer criação falhar, nenhuma tarefa é criada e a placa fica ociosa, sem fluxo serial, em vez de travar. Não há alocação dinâmica nos laços de tempo real.

A **sexta tarefa, `MotionIoT`**, só existe quando há configuração privada de rede (`iot_config.local.h`) ou no ambiente `esp32dev-iot-example`. Ela fica fixada em `PRO_CPU_NUM` (núcleo 0), junto da pilha Wi-Fi/lwIP, com prioridade 1 e pilha estática de 4096 bytes. O motivo é que `TaskSensorAcquire` espera o eco do HC-SR04 por até 25 ms com a prioridade mais alta no núcleo 1; no núcleo 0 a rede continua publicando e tratando PUBACK durante essa espera. Essa mudança (revisão de 12/11/2026) compila, mas seu efeito na placa ainda não foi medido.

| Tarefa FreeRTOS | Prioridade | Stack (Bytes) | Período / Gatilho | Responsabilidade Principal |
| :--- | :---: | :---: | :--- | :--- |
| **`TaskSensorAcquire`** | `4` (Alta) | `3072 B` | `vTaskDelayUntil` (`70 ms` padrão; `50..500 ms`) | Leitura física do HC-SR04 (timeout `25 ms`) e do TCRT5000 (`DO` no GPIO35). Alimenta `g_q_sensor_infer`, `g_q_sensor_tx` quando o fluxo USB está ativo e, se houver rede, a fila IoT (cópia sem espera). |
| **`TaskGestureInfer`** | `3` (Média-Alta) | `4096 B` | Bloqueio em `g_q_sensor_infer` (`portMAX_DELAY`) | Filtro causal (`tinyml_filter_step`), buffer circular (`W=10`), extração das 11 features canônicas, inferência TinyML (`tinyml_infer_proba`) e estabilizador temporal com cooldown. |
| **`TaskPetDomain`** | `2` (Média) | `4096 B` | `1000 ms` (`1 Hz`) + bloqueio em `g_q_cmd_pet` | Máquina de estados autoritativa do Pet (`pet_tick`, comandos, gestos, evolução) e persistência NVS com CRC32, skip sem mudança e throttle de `30 s`. |
| **`TaskSerialComm`** | `2` (Média) | `4096 B` | Varredura cooperativa (`5 ms`) | Único proprietário da `UART0` (`115200 baud`). Fluxo 100% puro JSON Lines v1 (`CORE_DEBUG_LEVEL=0`), parser Rx tolerante a falhas e telemetria `DIAG`. |
| **`TaskLcdDisplay`** | `1` (Baixa) | `3072 B` | `vTaskDelayUntil` (`200 ms` / `5 Hz`) | **Só é criada com `MOTIONLAB_LCD_HW_ENABLED=1`** (padrão 0, LCD fora da montagem). Monta o quadro 20×4 (`compose_display_frame`) e o escreve no LCD via I²C PCF8574 a 100 kHz. Sem LCD, a `TaskSerialComm` monta o mesmo quadro só quando vai enviá-lo ao notebook (`lcd_frame`), e `hwm_l` fica 0 no `DIAG`. |

---

## 2. Filas e Instrumentação em Tempo Real

- **Filas FreeRTOS:**
  - `g_q_sensor_infer` (`8 × sizeof(SensorRawFrame)`): `TaskSensorAcquire -> TaskGestureInfer`
  - `g_q_sensor_tx` (`8 × sizeof(SensorRawFrame)`): `TaskSensorAcquire -> TaskSerialComm`
  - `g_q_gesture_pet` (`6 × sizeof(GestureEvent)`): `TaskGestureInfer / Serial Rx -> TaskPetDomain`
  - `g_q_gesture_tx` (`6 × sizeof(GestureEvent)`): `TaskGestureInfer -> TaskSerialComm`
  - `g_q_cmd_pet` (`8 × sizeof(PetCmdQueueItem)`): `TaskSerialComm -> TaskPetDomain`
  - `g_q_pet_reply_tx` (`8 × sizeof(PetReplyQueueItem)`): `TaskPetDomain -> TaskSerialComm`
- **Telemetria (`FirmwareRuntimeMetrics` via comando `DIAG`):**
  - `acq_us` / `max_acq_us` (duração da aquisição física)
  - `inf_us` / `max_inf_us` (latência de filtragem + features + inferência TinyML)
  - `q_si`, `q_tx` (ocupação instantânea das filas)
  - `hwm_s`, `hwm_g`, `hwm_p`, `hwm_c`, `hwm_l` (stack high-water mark em bytes livres de cada task; `hwm_l` = 0 sem LCD)
  - Para medir na placa ao longo de minutos: `python -m terminal.bench monitor --serial-port <porta> --command DIAG` ([roteiro](../../docs/roteiro_bancada_embarcados.md))
  - `heap`, `min_heap` (memória livre atual e mínima histórica)
  - `drop_si`, `drop_tx`, `drop_g`, `to_us`, `nvs_w` (contadores de perda de amostras, timeouts ultrassônicos e gravações NVS)
  - `mdl`, `exp` (identificação explícita do modelo TinyML embarcado e status experimental `AWAITING_REAL_DATA`)
