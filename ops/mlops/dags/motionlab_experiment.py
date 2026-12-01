"""Pipeline de dados do MotionLab no Airflow: ingestão → preparação → treino → publicação.

- ingest: reúne o dataset bootstrap versionado e as sessões rotuladas que chegaram por MQTT em um
  snapshot imutável, identificado pelo hash do conteúdo. Na stack Docker as sessões são lidas do
  PostgreSQL (MOTIONLAB_DATABASE_URL); sem banco configurado, dos arquivos JSONL do consumidor.
- prepare: valida o snapshot, aplica o filtro causal, gera janelas e atributos e grava o arquivo
  que fica disponível para o treinamento.
- new_data: sem dados novos desde o último modelo publicado, encerra o fluxo aqui.
- train: busca de hiperparâmetros, validação agrupada, avaliação e registro no MLflow.
- publish: publica o modelo validado para a API de inferência e marca a versão no Model Registry.
"""
from datetime import datetime, timedelta, timezone
import os

from airflow.sdk import dag, task, get_current_context


PYTHON = "/opt/airflow/motionlab-venv/bin/python"
# Treino e publicação falam com o MLflow: uma queda passageira do serviço não deve perder a execução.
RETRY = {"retries": 2, "retry_delay": timedelta(minutes=1)}


@dag(schedule=os.environ.get("MOTIONLAB_DAG_SCHEDULE", "@daily"),
     start_date=datetime(2026, 11, 10, tzinfo=timezone.utc), catchup=False,
     max_active_runs=1, tags=["motionlab", "academic"])
def motionlab_experiment():
    @task
    def configuration():
        conf = get_current_context()["dag_run"].conf or {}
        cohort = conf.get("cohort", "demo")
        if cohort not in ("real", "synthetic", "demo"):
            raise ValueError("cohort inválida")
        return {"cohort": cohort, "force": bool(conf.get("force", False)),
                "data_root": os.environ.get("MOTIONLAB_DATA_ROOT", "/workspace/data"),
                "bootstrap_dir": os.environ.get("MOTIONLAB_BOOTSTRAP_DIR", "/workspace/bootstrap"),
                "airflow_run_id": get_current_context()["dag_run"].run_id}

    @task.external_python(python=PYTHON, expect_airflow=False)
    def ingest(spec):
        """Bootstrap + sessões recebidas por MQTT → snapshot endereçado pelo hash do conteúdo."""
        from dataclasses import asdict
        import datetime as dt
        import json
        import os
        import shutil
        from pathlib import Path
        from uuid import uuid4
        from ml.experiment import COHORT_ORIGIN, dataset_digest
        from ml.preprocessing.windowing import load_raw_records_from_path
        root = Path(spec["data_root"])
        rows, sources, copies, exports = [], {}, [], []

        def account(source, loaded):
            rows.extend(loaded)
            summary = sources.setdefault(source, {"files": 0, "records": 0, "sessions": set(), "participants": set()})
            summary["files"] += 1
            summary["records"] += len(loaded)
            summary["sessions"] |= {r.session_id for r in loaded}
            summary["participants"] |= {r.participant_id for r in loaded}

        bootstrap = Path(spec["bootstrap_dir"])
        # O bootstrap é simulado: só entra em coortes da mesma origem, nunca junto de dados reais.
        if COHORT_ORIGIN[spec["cohort"]] == "synthetic_simulator" and bootstrap.is_dir():
            for path in sorted(bootstrap.glob("*.csv")) + sorted(bootstrap.glob("*.jsonl")):
                account("bootstrap", load_raw_records_from_path(path))
                copies.append((path, f"bootstrap-{path.name}"))
        database = os.environ.get("MOTIONLAB_DATABASE_URL")
        if database:
            # Na stack, o consumidor MQTT grava as sessões no PostgreSQL e a ingestão lê de lá. Cada
            # sessão é conferida com o hash registrado na chegada.
            from ml.database import LabelledSessionStore
            received = LabelledSessionStore(database, connect_timeout=15, retry_after=0).load(spec["cohort"])
        else:
            received = {path.stem: load_raw_records_from_path(path)
                        for path in sorted((root / "raw" / spec["cohort"]).glob("*.jsonl"))}
        for session_id, loaded in sorted(received.items()):
            account("mqtt_sessions", loaded)
            exports.append((f"mqtt_sessions-{session_id}.jsonl", loaded))
        if not rows:
            raise ValueError("Nenhum dado para ingerir: sem bootstrap e sem sessões recebidas por MQTT.")
        digest = dataset_digest(rows)
        snapshot = root / "pipeline/snapshots" / digest[:16]
        if not (snapshot / "ingestion.json").is_file():
            staging = snapshot.with_name(f".{snapshot.name}-{uuid4().hex}")
            staging.mkdir(parents=True)
            for path, name in copies:
                shutil.copyfile(path, staging / name)
            for name, loaded in exports:
                # Mesmo formato do arquivo que o consumidor grava: uma leitura por linha.
                (staging / name).write_text("".join(json.dumps(asdict(r), allow_nan=False) + "\n" for r in loaded),
                                            encoding="utf-8")
            (staging / "ingestion.json").write_text(json.dumps({
                "dataset_sha256": digest, "cohort": spec["cohort"], "records": len(rows),
                "sessions": len({r.session_id for r in rows}), "participants": len({r.participant_id for r in rows}),
                "session_source": "postgresql" if database else "jsonl",
                "sources": {name: {"files": s["files"], "records": s["records"], "sessions": len(s["sessions"]),
                                   "participants": len(s["participants"])} for name, s in sources.items()},
                "created_at_iso": dt.datetime.now(dt.timezone.utc).isoformat()}, indent=2) + "\n", encoding="utf-8")
            try:
                staging.rename(snapshot)          # publica o snapshot inteiro de uma vez
            except OSError:
                shutil.rmtree(staging, ignore_errors=True)   # outra execução já publicou o mesmo conteúdo
        return {**spec, "raw_dir": str(snapshot), "dataset_sha256": digest}

    @task.external_python(python=PYTHON, expect_airflow=False)
    def prepare(spec):
        """Validação, filtro causal, janelas e atributos: os dados ficam prontos para o treinamento."""
        import json
        from pathlib import Path
        from ml.experiment import validate_corpus
        from ml.preprocessing.windowing import load_raw_records_from_path, preprocess_records, save_windows_csv
        root = Path(spec["data_root"])
        rows = load_raw_records_from_path(spec["raw_dir"])
        quality = validate_corpus(rows, spec["cohort"])
        if len({r.participant_id for r in rows}) < 5:
            raise ValueError("Demonstração acadêmica exige ao menos cinco grupos independentes.")
        windows = preprocess_records(rows)
        prepared = root / "pipeline/prepared"
        prepared.mkdir(parents=True, exist_ok=True)
        features = save_windows_csv(windows, prepared / f"{spec['dataset_sha256'][:16]}-windows.csv")
        (prepared / f"{spec['dataset_sha256'][:16]}-preparation.json").write_text(json.dumps({
            "dataset_sha256": spec["dataset_sha256"], "samples": len(rows), "windows": len(windows),
            "sessions": quality}), encoding="utf-8")
        trained = {}
        try:
            trained = json.loads((root / "pipeline/last_trained.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
        changed = spec["force"] or trained.get("dataset_sha256") != spec["dataset_sha256"] or trained.get("cohort") != spec["cohort"]
        return {**spec, "features_csv": str(features), "windows": len(windows), "changed": bool(changed)}

    @task.short_circuit
    def new_data(spec):
        """Sem dados novos desde o último modelo publicado, treino e publicação são pulados."""
        return bool(spec["changed"])

    @task.external_python(python=PYTHON, expect_airflow=False, **RETRY)
    def train(spec):
        import os
        from ml.experiment import run_experiment
        from ml.training.models import TrainingConfig
        from pathlib import Path
        # O retreino agendado roda com 1 CPU e usa o perfil compacto da busca; a grade completa roda
        # no experimento de referência.
        run = run_experiment(spec["raw_dir"], cohort=spec["cohort"],
                             output_root=str(Path(spec["data_root"]) / "experiments"),
                             leave_one_out=True, search="grid", search_profile="compact",
                             training_config=TrainingConfig(include_learned_baseline=True,
                                                            include_extended_candidates=True),
                             orchestration={"engine": "apache_airflow", "dag_id": "motionlab_experiment", "run_id": spec["airflow_run_id"]},
                             tracking_uri=os.environ.get("MLFLOW_TRACKING_URI"))
        return {**spec, "run_dir": str(run)}

    @task.external_python(python=PYTHON, expect_airflow=False, **RETRY)
    def publish(spec):
        import json
        import os
        from pathlib import Path
        from uuid import uuid4
        from ml.deployment import publish_experiment
        root = Path(spec["data_root"])
        if spec["cohort"] != "demo":
            return {"status": "promotion_requires_operator", "run_dir": spec["run_dir"]}
        published = publish_experiment(spec["run_dir"], root / "pipeline/deployment.json", root / "experiments")
        # A versão que passou a servir a API recebe o alias "producao" no Model Registry.
        registry = json.loads((Path(spec["run_dir"]) / "manifest.json").read_text(encoding="utf-8")).get("tracking", {}).get("registry")
        if registry and os.environ.get("MLFLOW_TRACKING_URI"):
            from mlflow import MlflowClient
            MlflowClient(tracking_uri=os.environ["MLFLOW_TRACKING_URI"]).set_registered_model_alias(
                registry["name"], "producao", registry["version"])
            published["registry"] = {**registry, "alias": "producao"}
        marker = root / "pipeline/last_trained.json"
        temporary = marker.with_name(f".{marker.name}-{uuid4().hex}.tmp")
        temporary.write_text(json.dumps({"dataset_sha256": spec["dataset_sha256"], "cohort": spec["cohort"],
                                         "experiment_id": published["experiment_id"]}) + "\n", encoding="utf-8")
        temporary.replace(marker)
        return published

    prepared = prepare(ingest(configuration()))
    trained = train(prepared)
    new_data(prepared) >> trained      # o corte por falta de dados novos vem antes do treino
    publish(trained)


motionlab_experiment()
