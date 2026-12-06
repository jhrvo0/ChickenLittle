# Plano: LED como atuador comandado pelo dashboard

> **Plano para aprovação, sem código.** Só vale implementar se o enunciado exigir um atuador comandado pelo dashboard (dúvida 2 de [`sistemas_embarcados.md`](sistemas_embarcados.md)). Hoje a placa só publica; receber comando é uma mudança de contrato, de segurança e de interface.

## Hardware

- **Placa:** confirmar o modelo pelo verso. Os registros do projeto citam uma NodeMCU ESP-32S v1.1 de 38 pinos; a DevKitC V4 oficial não tem LED de usuário. Se a placa tiver LED ligado ao GPIO2, ele pode servir para um primeiro teste. O GPIO2 é pino de *strapping*, então o LED externo vai em outro pino.
- **LED externo:** um LED de 3 mm ou 5 mm com resistor de **330 Ω** em série, do **GPIO23** ao GND. Com 3,3 V e LED vermelho (cerca de 2 V), a corrente fica perto de 4 mA, bem abaixo do limite do pino.
- **Por que o GPIO23:** está livre na montagem (usados: 5, 34, 35; reservados: 21 e 22 do LCD antigo e 36 e 39, de entrada); não é pino de *strapping*, não é da flash, não é só-entrada; existe nas placas de 38 pinos.
- **Montagem:** com a placa fora da USB; atualizar [`bench_verified_wiring.md`](bench_verified_wiring.md), a netlist (`hardware/netlist/`), o Wokwi (`hardware/wokwi/montagem_atual/diagram.json`) e [`hardware_safety.md`](hardware_safety.md).

## Comando

| Caminho | Como | Observação |
|---|---|---|
| USB (primeiro) | comando curto `LED ON`, `LED OFF`, `LED BLINK <ms>` e o equivalente JSONL, com `ack` | não depende de rede; dá para testar no dia da bancada |
| MQTT (depois) | a placa assina `motionlab/v1/devices/<id>/commands`, QoS 1; responde em `.../command_acks` | exige ACL nova: a placa só lê o próprio tópico de comandos; só a conta do dashboard escreve nele |

Formato do comando MQTT: `{"schema_version":1,"kind":"command","command_id":"<uuid>","action":"led","value":"on|off|blink","blink_ms":500,"expires_at_ms":...}`. A placa ignora comandos repetidos (mesmo `command_id`), expirados ou maiores que 256 bytes, e responde com `ok` ou o motivo da recusa.

## Mudanças por área

| Área | Arquivos | O quê |
|---|---|---|
| Firmware | `firmware/main/pinout_config.h`, novo `firmware/actuators/led.*`, `firmware/communication/jsonl_protocol.cpp`, `iot_transport.cpp` | pino, estado do LED, comando USB, assinatura MQTT na tarefa de rede (núcleo 0), sem bloquear a aquisição |
| Contratos | [`protocol.md`](protocol.md), [`mqtt_iot_v1.md`](mqtt_iot_v1.md) | comando, ACK e erros |
| Broker | `ops/iot/mosquitto-lan.acl`, `ops/iot/provision_broker.py` | conta do dashboard e regras de leitura e escrita |
| Dashboard | `terminal/web/` (**parte de ML/interface: só com o ok do grupo**) | botão "LED" com estado e ACK, marcado REAL |
| Testes | `tests/` | parser do comando, ACL, recusa de comando inválido, interface (Node) |
| Documentação | relatório, índice e matriz | atuador descrito, com o que foi medido |

## Ordem e esforço

1. Comando pela USB e LED na placa: menor risco; dá para demonstrar sozinho.
2. Botão no dashboard usando a USB.
3. Comando por MQTT, com ACL e testes de recusa.

Estimativa: o passo 1 cabe em um dia com a placa; os passos 2 e 3 dependem do ok do grupo para mexer em `terminal/web/` e do tempo até 12/12.

## Riscos

- Mexer na tarefa de rede pode afetar a vazão medida em 12/11: refazer o ensaio de 30 s depois.
- Comando por rede aumenta a superfície de ataque: ACL estrita, TLS mantido, nenhum comando além do LED.
- Fio novo na protoboard: seguir as regras de segurança; nunca ligar com a placa na USB.
