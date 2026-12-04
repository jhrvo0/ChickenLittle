# Evidências de Sistemas Embarcados — 02/12/2026

## `ipv6-demo.json` — MQTT sobre IPv6

Gerado por `python ops/iot/ipv6_demo.py --out docs/evidencias/embarcados-2026-12-02/ipv6-demo.json`
(macOS, Mosquitto 2.1.4).

- `ipv6: true`: publicador e assinante conectados em `::1` com sockets `AF_INET6`.
- 20/20 mensagens publicadas com QoS 1, confirmadas e recebidas.
- TLS 1.3 com verificação do certificado, usuário e senha, ACL e acesso anônimo desligado.

**Escopo:** processos no notebook. A ESP32 não participa desta demonstração; o firmware
publica por IPv4.

## Ensaio MQTT com a placa (mesmo dia, registro bruto em `ops/iot/local/`, fora do Git)

Firmware `esp32dev` com configuração IoT local, broker Mosquitto com TLS (porta 8883) na
LAN e consumidor `ml.mqtt_ingestion` com `--allow-devices --allow-real`.

- `IOT_DIAG`: `state=online`, `retry=0`, `puberr=0`, fila de 1 a 2 de 32.
- Cerca de 14 amostras/s no SQLite (período de 70 ms), `data_origin=real_hardware`.
- 46 amostras descartadas só no início, enquanto Wi-Fi e TLS conectavam (fila de 32
  cheia); nenhum descarte novo depois de `online`.
- Ensaios de queda (broker parado, Wi-Fi fora) ainda não executados.
