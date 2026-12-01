# Roteiro de bancada: medir o firmware na placa e alongar o ensaio de Wi-Fi/MQTT

Roteiro para os blocos de bancada de Sistemas Embarcados: gravar o firmware atual, medir latência, memória e pilhas na ESP32 e repetir e alongar o ensaio de Wi-Fi/MQTT de 12/11. **Nada aqui foi executado ainda.** Cada número só entra no relatório depois de medido, com data, commit do firmware e duração.

Antes de tocar na placa, leia [`hardware_safety.md`](hardware_safety.md). Regras que não mudam:

- fio só se mexe com a placa **fora da USB**;
- o ECHO do HC-SR04 só chega ao GPIO34 **pelo divisor** (1 kΩ em série; 1 kΩ + 300 Ω para o terra); o TCRT5000 fica em **3,3 V**; o LCD não volta;
- **um programa por vez** na porta serial (feche o dashboard e monitores antes dos comandos abaixo);
- nada é gravado sem **backup integral da flash** antes;
- o broker fica só na rede local, com TLS e senha; nada de abrir porta no roteador nem desligar a verificação do certificado.

Comandos na raiz do repositório, com o ambiente virtual ativo. No Windows, `python` é `.\.venv\Scripts\python.exe` e a porta é algo como `COM3`; no Linux, `/dev/ttyUSB0`.

## 0. Preparação (sem a placa)

| Passo | Comando | Esperado |
|---|---|---|
| Código atualizado | `git pull` | branch com o firmware a gravar |
| Testes de embarcados | `python -m pytest -q -k "firmware or iot or protocol or serial or bench or lcd or echo or hardware or wokwi"` | todos aprovados |
| Build | `python -m platformio run -d firmware -e esp32dev` | `SUCCESS` |
| Anotar o commit | `git rev-parse --short HEAD` | vai no relato |

## 1. Placa conectada, sem gravar nada

1. Confira a montagem com [`bench_verified_wiring.md`](bench_verified_wiring.md), com a placa fora da USB. Só então ligue a USB.
2. Ache a porta: `python -m terminal.bench ports`.
3. Identifique a flash: `python -m platformio pkg exec -p tool-esptoolpy -- esptool.py --port <porta> flash_id`. Anote o tamanho (esperado: 4 MB).

## 2. Backup integral da flash (obrigatório antes de gravar)

```
python -m platformio pkg exec -p tool-esptoolpy -- esptool.py --port <porta> read_flash 0 0x400000 ops/iot/local/backup-flash-AAAA-MM-DD.bin
python -m platformio pkg exec -p tool-esptoolpy -- esptool.py --port <porta> verify_flash 0 ops/iot/local/backup-flash-AAAA-MM-DD.bin
```

O segundo comando precisa terminar com `-- verify OK`. Anote o SHA-256 do arquivo (`certutil -hashfile <arquivo> SHA256` no Windows, `sha256sum <arquivo>` no Linux). `ops/iot/local/` é ignorada pelo Git: o backup nunca vai para o repositório. **Sem `verify OK`, pare aqui.**

## 3. Gravar o firmware (só com o ok do responsável)

```
python -m platformio run -d firmware -e esp32dev -t upload --upload-port <porta>
```

Se a gravação não começar, segure o botão **IO0/BOOT**, toque em **EN** e solte o IO0 quando aparecer `Connecting...`.

## 4. Inicialização e fluxo USB

```
python -m terminal.bench inspect --serial-port <porta> --duration 60 --expected-period-ms 70
```

Esperado: quadros chegando a cerca de 14 Hz, sem erros de parse. Anote frequência, jitter, perdas e timeouts do ultrassom.

## 5. Medição na placa (bloco 3)

Com alguém fazendo gestos na frente do sensor, deixe o monitor consultar o `DIAG` a cada 10 s por 10 minutos:

```
python -m terminal.bench monitor --serial-port <porta> --command DIAG --duration 600 --interval 10 --out docs/evidencias/embarcados-AAAA-MM-DD/diag-monitor.jsonl
```

O arquivo guarda cada resposta e, na última linha, o resumo (mínimo, máximo, primeiro, último e variação de cada campo). A saída do terminal precisa dizer `ORIGEM: PHYSICAL_ESP32`. O `DIAG` não tem MAC nem credenciais, então este arquivo pode ir para o Git.

O que anotar:

| Campo do `DIAG` | Significado | Como relatar |
|---|---|---|
| `inf_us`, `max_inf_us` | latência de filtro + atributos + MLP, por janela | típico (último `inf_us`) e pior caso (`max_inf_us`) |
| `acq_us`, `max_acq_us` | duração da leitura dos sensores | típico e pior caso |
| `heap`, `min_heap` | memória livre agora e a menor desde o boot | `min_heap` do fim do ensaio |
| `hwm_s`, `hwm_g`, `hwm_p`, `hwm_c` | folga mínima da pilha de cada tarefa, em bytes | menor valor de cada uma |
| `hwm_l` | pilha da tarefa do LCD | **tem que ser 0**: sem LCD, a tarefa não é criada |
| `drop_si`, `drop_tx`, `drop_g`, `to_us` | descartes nas filas e timeouts do ultrassom | variação durante o ensaio |
| `mdl`, `exp` | modelo embarcado e status | `mlp_compact`, `AWAITING_REAL_DATA` |

Latência medida **não** é acerto dos gestos: não escreva nada sobre precisão a partir destes números.

Depois, feche o terminal do monitor, abra `python -m terminal.web` (endereço `http://127.0.0.1:8767`, não `localhost`), escolha a placa como fonte (não DEMO) e confira os sinais ao vivo. As capturas de tela são do responsável.

## 6. Wi-Fi/MQTT (bloco 4)

Siga o "Procedimento físico posterior" de [`motionlab_fase_e.md`](motionlab_fase_e.md) para o broker com TLS (`ops/iot/`), o arquivo privado `firmware/communication/iot_config.local.h` e o consumidor com SQLite isolado. Se o IP do notebook mudou desde 12/11, emita o certificado de novo pelo provisionador. Grave com o mesmo cuidado da seção 3 (o binário com credenciais fica privado).

Em cada ensaio, acompanhe o `IOT_DIAG`. A resposta dele tem o identificador da placa (derivado do MAC), então o registro bruto fica em `ops/iot/local/`:

```
python -m terminal.bench monitor --serial-port <porta> --command IOT_DIAG --duration <segundos> --interval 5 --out ops/iot/local/iot-<ensaio>-AAAA-MM-DD.jsonl
```

Campos: `state` (precisa voltar a `online`), `q` (ocupação da fila de 32), `drop` (descartes acumulados), `ack` (PUBACKs), `retry` (reconexões), `puberr` (erros de publicação), `hwm` (pilha da tarefa de rede).

Para contar o que chegou ao banco, com o consumidor parado ou entre ensaios:

```
python -c "import sqlite3,sys; db=sqlite3.connect(sys.argv[1]); [print(r) for r in db.execute('select session_id, count(*), min(sample_idx), max(sample_idx), max(sample_idx)-min(sample_idx)+1-count(*) as lacunas, max(dropped_total) from samples group by session_id')]" <caminho-do-sqlite>
```

`lacunas` é quantas amostras faltam na sequência daquela sessão. A chave primária `(device_id, session_id, sample_idx)` impede registro duplicado no banco. Uma reentrega só aparece no log do consumidor.

| Ensaio | Como fazer | Duração |
|---|---|---|
| A. Repetição do de 12/11 | rede estável, período de 70 ms | 30 s |
| B. Contínuo | rede estável | 10 min |
| C. Broker parado | parar o broker, esperar, religar | 1 a 2 min parado, mais 2 min depois |
| D. Wi-Fi fora | desligar o Wi-Fi do roteador ou afastar a placa, esperar, religar | 1 a 2 min fora, mais 2 min depois |
| E. Reinício da placa | botão EN | 2 min depois do boot |

O ensaio A se compara com o de 12/11 (432 amostras em 30 s, nenhum descarte novo). A fila da placa é volátil e tem 32 posições: em quedas longas ela **perde** amostras. O objetivo é medir quanto, não esconder.

## 7. Modelo do relato (`docs/motionlab_bancada_AAAA-MM-DD.md`)

Copie, preencha e apague o que não foi feito. Onde não houve medição, escreva **não executado**.

```markdown
# Ensaio de bancada — DD/MM/AAAA

Operador: <nome>. Placa: <modelo do verso da placa>. Firmware: commit <hash>, ambiente <esp32dev ou IoT>.
Backup da flash: 4 MB, verify OK, SHA-256 <primeiros 16 caracteres>, guardado em ops/iot/local/.

## Medição do firmware (DIAG, 10 min com gestos)
| Medida | Valor | Observação |
|---|---|---|
| Latência de inferência típica (`inf_us`) | | |
| Latência de inferência pior caso (`max_inf_us`) | | |
| Aquisição típica / pior caso (`acq_us` / `max_acq_us`) | | |
| Memória livre mínima (`min_heap`) | | |
| Menor folga de pilha (`hwm_s` / `hwm_g` / `hwm_p` / `hwm_c`) | | |
| Tarefa do LCD (`hwm_l`) | | esperado 0 |
| Descartes e timeouts no período | | |
Registro: docs/evidencias/embarcados-AAAA-MM-DD/diag-monitor.jsonl.

## Wi-Fi/MQTT
| Ensaio | Duração | Amostras no banco | Lacunas | Descartes (antes → depois) | Reconexões | Erros de publicação | Estado final |
|---|---|---|---|---|---|---|---|
| A. 30 s a 70 ms | | | | | | | |
| B. 10 min | | | | | | | |
| C. Broker parado X min | | | | | | | |
| D. Wi-Fi fora X min | | | | | | | |
| E. Reinício da placa | | | | | | | |

## Limites
- Medições de um único ensaio, nesta placa e nesta rede.
- Latência medida não é acerto dos gestos.
- <o que não foi executado e por quê>
```

Com os números em mãos, atualize os trechos que dizem que isso nunca foi medido: [`indice_entrega.md`](indice_entrega.md), seção 5, [`sistemas_embarcados.md`](sistemas_embarcados.md) e o relatório de Embarcados. Passe os números a quem cuida do relatório de ML.
