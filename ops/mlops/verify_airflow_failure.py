"""Falha real de DAG: configuração inválida não substitui modelo publicado."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

from sqlalchemy import create_engine, text

root = Path(os.environ.get("MOTIONLAB_DATA_ROOT", "/workspace/data"))
pointer = root / "pipeline/deployment.json"
before = hashlib.sha256(pointer.read_bytes()).hexdigest()
result = subprocess.run(["airflow", "dags", "test", "motionlab_experiment", "--conf", json.dumps({"cohort": "invalid"})], capture_output=True, text=True)
(root / "pipeline/airflow-invalid.log").write_text(result.stdout + result.stderr, encoding="utf-8")
# Mesma conexão do Airflow: PostgreSQL na stack, ou o arquivo SQLite de AIRFLOW_HOME.
url = os.environ.get("AIRFLOW__DATABASE__SQL_ALCHEMY_CONN") or "sqlite:///" + (Path(os.environ["AIRFLOW_HOME"]) / "airflow.db").as_posix()
with create_engine(url).connect() as connection:
    row = connection.execute(text("select run_id, state from dag_run where dag_id=:dag order by id desc limit 1"),
                             {"dag": "motionlab_experiment"}).fetchone()
    tasks = {task: state for task, state in connection.execute(
        text("select task_id, state from task_instance where dag_id=:dag and run_id=:run"),
        {"dag": "motionlab_experiment", "run": row[0]}).fetchall()}
after = hashlib.sha256(pointer.read_bytes()).hexdigest()
passed = row[1] == "failed" and tasks.get("configuration") == "failed" and before == after
evidence = {"status": "passed" if passed else "failed", "cli_exit_code": result.returncode,
            "dag_run_id": row[0], "dag_state": row[1], "tasks": tasks, "deployment_unchanged": before == after}
(root / "pipeline/airflow-failure-drill.json").write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8")
print(json.dumps(evidence))
sys.exit(0 if passed else 1)
