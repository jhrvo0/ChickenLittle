# Verificação de Aprendizado de Máquina em 01/12/2026

Registro do que foi executado para conferir a parte de Aprendizado de Máquina depois da ampliação da grade de busca, do intervalo de confiança do teste e do novo diagnóstico de ajuste. Tudo usa **dados simulados**; nada aqui comprova desempenho físico.

## Stack Docker subida do zero

A stack foi iniciada em uma cópia limpa do commit `b3cacfb` (extraída com `git archive` para uma pasta vazia), com um único comando:

```
docker compose up --build -d
python ops/mlops/verify_stack.py --faults --output docs/evidencias/am-2026-12-01/integration.json
```

O verificador recebeu também `--compose-file` e `--data-root`, apontando para a cópia.

| O que foi conferido | Resultado | Arquivo |
|---|---|---|
| Verificador de ponta a ponta, com falhas | **26 de 26 conferências aprovadas**: 18 de funcionamento e 8 de falha e recuperação (consumidor, broker, API, MLflow e banco de dados derrubados um por vez) | [`verify-stack.log`](verify-stack.log), [`integration.json`](integration.json) |
| DAG na subida da stack | As seis tarefas concluídas; o treino, com a grade compacta, levou 4 min 6 s | [`airflow-dag.log`](airflow-dag.log), execução `manual__2026-12-01T23:20:23` |
| Execução agendada sem dados novos | Encerrou depois de `new_data`, sem treinar | [`airflow-dag.log`](airflow-dag.log), execução `scheduled__2026-12-01T23:15:00` |
| Execução agendada com dados novos | Depois das sessões publicadas pelo verificador, o DAG retreinou (4 min 44 s) e publicou; a API passou a servir o modelo novo sem intervenção | [`airflow-dag.log`](airflow-dag.log), execução `scheduled__2026-12-01T23:30:00` |
| Treinos do pipeline | Perfil `compact` da grade, 49 combinações; modelo selecionado `mlp_compact`; F1 de teste com IC 95% no registro | [`pipeline-treinos.json`](pipeline-treinos.json) |
| Dashboard com os campos novos | Painel de modelos com "grade compacta", 49 combinações, "profundidade sem limite" e "profundidade da base" | [`painel-modelos.png`](painel-modelos.png) |
| Dashboard em operação | Leituras por MQTT classificadas ao vivo, seis serviços no ar, nenhuma leitura perdida | [Figura 10 do relatório](../../../reports/figuras-am/painel_operacao.png) |
| Serviços ao fim da verificação | Todos no ar; `airflow`, `airflow-init` e `publisher` encerram com código 0 por desenho | [`compose-status.log`](compose-status.log) |

No perfil compacto a grade é curta de propósito, e por isso há vencedores em borda: o campo `boundary_hits_expandable` de [`pipeline-treinos.json`](pipeline-treinos.json) lista quais. A análise de bordas do relatório vale para a grade completa do experimento de referência.

## Experimento de referência e testes

| O que foi conferido | Resultado |
|---|---|
| Experimento de referência `20261201T230248_7b8c0c14` | Executado a partir do commit `b3cacfb`, com a árvore limpa (`git_dirty: false`); registro em [`reports/experimento/`](../../../reports/experimento/README.md) |
| Determinismo | Segunda execução do mesmo comando (`20261201T233903_626090c2`): das 3.933 folhas de `manifest.json` e `evaluation.json`, 3.909 são idênticas. As 24 que diferem são o identificador, o horário, o estado do git, os identificadores do MLflow, a latência medida e o hash de `ml/report_assets.py`, alterado entre as duas execuções (gera as tabelas do relatório e não participa do treino). Todas as métricas e o cabeçalho C++ exportado são idênticos |
| Testes em Python | `python -m pytest -q`: 801 testes, **791 aprovados e 10 pulados**, nenhuma falha. Os pulados dependem de recursos externos (PostgreSQL real, peças do Fritzing e Mosquitto instalado) |
| Testes de interface | `node --test tests/test_lab_ui.cjs tests/test_web_ui.cjs tests/test_guide_ui.cjs tests/test_piano_ui.cjs`: 35 aprovados, nenhuma falha |
| Relatório SBC | 14 páginas A4, uma coluna, margens de 3,5 cm (topo), 2,5 cm (base) e 3,0 cm (laterais); Abstract e Resumo com 10 linhas cada, na primeira página; sem cabeçalho, rodapé ou número de página |

## O que não foi feito

- **Firmware:** `firmware/` não foi alterado. Ele continua com a MLP 32×16 do experimento de referência anterior (`20261201T043111_071657c0`); a MLP 64×32 do experimento novo foi exportada e teve a paridade Python/C++ conferida no computador, mas não foi embarcada.
- **Dados reais:** nenhuma sessão com pessoas foi coletada.
- **Placa:** latência e memória na ESP32 continuam sem medição.
