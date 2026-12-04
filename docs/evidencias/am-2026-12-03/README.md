# Verificação da stack em 03/12/2026

Depois de a API passar a mostrar o experimento com dados reais (`reports/experimento_real`), o verificador `ops/mlops/verify_stack.py` foi atualizado: a coorte real precisa aparecer como `evaluated`, com `source: versioned_reference` e o mesmo identificador e hash do experimento versionado, e não como `pending`.

Execução contra a stack em funcionamento (projeto Compose `motionlab`, MLflow e Airflow publicados em 25000 e 28080 nesta máquina), sem falhas injetadas, para não derrubar os serviços em uso:

```
COMPOSE_PROJECT_NAME=motionlab python ops/mlops/verify_stack.py --mlflow http://127.0.0.1:25000 --airflow http://127.0.0.1:28080 --output integration.json
```

Resultado: **18 de 18 conferências aprovadas** (`integration.json`, `verify-stack.log`). As oito conferências de recuperação (`--faults`) têm a evidência de 01/12 em [`../am-2026-12-01/`](../am-2026-12-01/README.md).
