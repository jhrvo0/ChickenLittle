# Evidências de Embarcados · 01/12/2026

Execução **somente em software**: nada foi gravado na placa e nenhuma rede foi conectada. Nenhum número desta pasta é medição física.

## Build do firmware (bloco 1)

Clone limpo, sem PlatformIO instalado antes, com a plataforma fixada em [`firmware/platformio.ini`](../../../firmware/platformio.ini): `platformio/espressif32 @ 7.0.1` e `framework-arduinoespressif32 @ 3.20017.241212` (Arduino-ESP32 2.0.17, ESP-IDF 4.4). Log completo: [`build-firmware.log`](build-firmware.log).

| Ambiente | Resultado | RAM estática | Flash (app, 1,25 MB) |
|---|---|---|---|
| `esp32dev` | SUCCESS | 55.252 B de 327.680 B (16,9%) | 909.693 B de 1.310.720 B (69,4%) |
| `esp32dev-iot-example` | SUCCESS | 55.560 B de 327.680 B (17,0%) | 925.353 B de 1.310.720 B (70,6%) |

- Primeiro build com as mudanças da [revisão de 12/11](../../revisao_firmware_testes_2026-11-12.md) (LCD desligado por padrão, rede no núcleo 0, checagem de alocação). Compilaram sem correção e sem nenhum aviso do compilador nos arquivos do projeto.
- O build do checkpoint ([log de 12/11](../../academico/checkpoint_2026-11-12/evidencias/build-firmware.log): RAM 7,5%, flash 24,6%) não compilava `iot_core.cpp` nem `iot_transport.cpp`. O aumento vem da pilha Wi-Fi/MQTT/TLS que hoje entra nos dois ambientes.
- "RAM estática" é o que o linker reserva. A memória livre em execução (`heap`, `min_heap`) só sai do comando `DIAG` na placa, e ainda não foi medida (bloco 3).

## Modelo do experimento final no firmware (bloco 2)

- Experimento rodado em 01/12/2026 com o comando de [`reports/experimento/README.md`](../../../reports/experimento/README.md), com `--verify-cpp`, em 2 min 17 s. Identificador: `20261201T124209_d3e4315f`. Mesmo hash do dataset da referência `20261201T043111_071657c0`.
- F1-macro no teste reservado, comparado com [`reports/experimento/evaluation.json`](../../../reports/experimento/evaluation.json): **idêntico nas quatro casas** para os sete modelos (MLP 0,9695; Regressão Logística 0,9534; Random Forest 0,9533; Árvore 0,9094; KNN 0,8820; AdaBoost 0,7663; regras 0,5463).
- Paridade C++ do experimento: 320 janelas, concordância de classe 1,0, diferença máxima de probabilidade 6,1e-07, sem alocação dinâmica. Isso foi verificado **no computador**, não na placa (`NOT_VALIDATED_ON_ESP32_HARDWARE`).
- `firmware/gestures/tinyml_model.h` foi copiado sem edição. A MLP passou de 16×8 (modelo de 29/10) para 32×16, alfa 0,01, como descreve o relatório de ML. O cabeçalho continua `AWAITING_REAL_DATA`.
- Build com o modelo novo ([`build-firmware-modelo.log`](build-firmware-modelo.log)):

| Ambiente | Resultado | RAM estática | Flash (app) |
|---|---|---|---|
| `esp32dev` | SUCCESS | 55.252 B (16,9%) | 912.157 B (69,6%), +2.464 B |
| `esp32dev-iot-example` | SUCCESS | 55.560 B (17,0%) | 927.817 B (70,8%), +2.464 B |

Latência e memória do modelo **na placa** continuam sem medição (bloco 3).

## Tarefa do LCD só com LCD físico

Sem LCD (padrão, `MOTIONLAB_LCD_HW_ENABLED=0`), a `TaskLcdDisplay` deixou de ser criada; a tarefa serial monta o quadro 20×4 da interface antiga só quando vai enviá-lo. Build ([`build-firmware-sem-tarefa-lcd.log`](build-firmware-sem-tarefa-lcd.log)), sem avisos do compilador:

| Ambiente | Resultado | RAM estática | Flash (app) |
|---|---|---|---|
| `esp32dev` | SUCCESS | 55.380 B (16,9%) | 911.373 B (69,5%) |
| `esp32dev-iot-example` | SUCCESS | 55.688 B (17,0%) | 927.037 B (70,7%) |
| `esp32dev` com `-D MOTIONLAB_LCD_HW_ENABLED=1` | SUCCESS | 55.508 B (16,9%) | 923.597 B (70,5%) |

A RAM estática subiu 128 B (buffers estáticos da montagem do quadro); em troca, sem LCD, a pilha de 3.072 B da tarefa e seu controle deixam de ser alocados no boot. O ganho real de memória livre só aparece no `DIAG` da placa (`min_heap`), ainda não medido.
