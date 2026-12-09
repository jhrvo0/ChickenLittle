# Evidências de Sistemas Embarcados — 03/12/2026

- `mqtt-ensaio-longo.json`: ensaio de MQTT com a placa deixado ligado na noite de 02 para 03/12 (211.490 amostras em duas inicializações). Calculado do SQLite do consumidor (`ops/iot/local/`, fora do Git) pelas lacunas de `sample_idx`; identificadores de dispositivo e sessão omitidos. Em todos os trechos, as amostras ausentes coincidem com o contador `dropped_total` enviado pela placa.
- `diag-placa-2026-12-02.txt`: resposta do `DIAG` na ESP32 logo após gravar o firmware atual (sem IoT), fonte da Tabela 1 do relatório.

Ambos alimentam o relatório [`../../Projeto_Embarcados_Grupo5.pdf`](../../Projeto_Embarcados_Grupo5.pdf).
