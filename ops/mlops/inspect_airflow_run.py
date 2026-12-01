"""Consulta somente leitura de um run identificado no banco de metadados do Airflow.

Usa a mesma conexão do Airflow (PostgreSQL na stack; o arquivo SQLite de AIRFLOW_HOME quando
nenhuma conexão está configurada).
"""
import json
import os
from pathlib import Path
import sys

from sqlalchemy import create_engine, text

url = os.environ.get("AIRFLOW__DATABASE__SQL_ALCHEMY_CONN") or "sqlite:///" + (Path(os.environ["AIRFLOW_HOME"]) / "airflow.db").as_posix()
run = {"dag": "motionlab_experiment", "run": sys.argv[1]}
with create_engine(url).connect() as connection:
    row = connection.execute(text("select state from dag_run where dag_id=:dag and run_id=:run"), run).fetchone()
    tasks = connection.execute(text("select task_id, state from task_instance where dag_id=:dag and run_id=:run"), run).fetchall()
print(json.dumps({"run_id": sys.argv[1], "state": row[0] if row else None, "tasks": {task: state for task, state in tasks}}))
