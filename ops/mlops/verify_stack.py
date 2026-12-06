"""Verificação real HTTP/MQTT; --faults reinicia exclusivamente serviços deste Compose."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import queue
import re
import subprocess
import sys
import threading
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from ml.collection.synthetic import generate_synthetic_session
from ml.experiment import dataset_digest
import paho.mqtt.client as mqtt


def native_compose_command(compose_file=None):
    """Docker instalado no próprio sistema (macOS, Linux ou Docker Desktop no Windows)."""
    return ["docker", "compose", "-f",
            str(compose_file or Path(__file__).resolve().parents[2] / "docker-compose.yml")]


def compose_command(compose_file=None):
    """Use Docker nativo no macOS/Linux e preserve a bancada Windows/WSL."""
    if sys.platform == "win32":
        return ["wsl", "-d", "Ubuntu", "--", "docker", "compose", "-f",
                compose_file or "/mnt/y/src/ChickenLittle/ops/mlops/compose.yaml"]
    return native_compose_command(compose_file)


def select_compose_command(compose_file=None, mode="auto"):
    """Escolhe como chamar o Compose: `native`, `wsl` ou `auto`.

    No Windows, `auto` usa o Docker nativo quando o comando `docker` existe (Docker Desktop) e o
    arquivo indicado não é um caminho do WSL (`/mnt/...`); caso contrário mantém a bancada WSL.
    """
    import shutil

    if mode not in ("auto", "native", "wsl"):
        raise ValueError("Modo do Docker: auto, native ou wsl.")
    if mode == "native":
        return native_compose_command(compose_file)
    if mode == "wsl":
        return compose_command(compose_file)
    wsl_path = isinstance(compose_file, str) and compose_file.startswith("/mnt/")
    if sys.platform == "win32" and shutil.which("docker") and not wsl_path:
        return native_compose_command(compose_file)
    return compose_command(compose_file)


def wait_for(fn, timeout=180):
    deadline, last = time.monotonic() + timeout, None
    while time.monotonic() < deadline:
        try:
            result = fn()
            if result:
                return result
        except (OSError, ValueError, URLError, RuntimeError, subprocess.SubprocessError) as exc:
            # RuntimeError: comando do Compose recusado enquanto um serviço ainda está subindo.
            last = str(exc)
        time.sleep(1)
    raise RuntimeError(f"Condição não atingida em {timeout}s: {last}")


def verify(args):
    evidence = {"schema_version": 1, "software_only": True, "checks": [], "status": "running"}
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)

    def record(name, **data):
        evidence["checks"].append({"check": name, "status": "passed", **data})
        output.write_text(json.dumps(evidence, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(json.dumps(evidence["checks"][-1], ensure_ascii=False), flush=True)

    def http(path, body=None, *, web=False):
        headers = {"Content-Type": "application/json"}
        if web:
            headers["X-MotionPet-Key"] = key
        request = Request((args.dashboard if web else args.api) + path,
                          json.dumps(body).encode() if body is not None else None, headers)
        try:
            response = urlopen(request, timeout=5)
        except HTTPError as exc:
            response = exc
        with response:
            return response.status, json.load(response)

    def compose(*command):
        base = select_compose_command(args.compose_file, getattr(args, "docker", "auto"))
        result = subprocess.run([*base, *command], capture_output=True, text=True, timeout=45)
        if result.returncode:
            raise RuntimeError(result.stderr[-2000:])
        return result.stdout

    def psql(database, sql):
        """Consulta direta ao PostgreSQL da stack (o banco não publica porta no host)."""
        return compose("exec", "-T", "postgres", "psql", "-U", "motionlab", "-d", database, "-tAc", sql).strip()

    receipts, ready = queue.Queue(), threading.Event()
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="motionlab-verify-" + uuid4().hex[:8])
    client.on_connect = lambda c, *_: c.subscribe("motionlab/v1/receipts/+", qos=1)
    client.on_subscribe = lambda *_: ready.set()
    client.on_message = lambda _c, _u, m: receipts.put(json.loads(m.payload))

    def publish(payload, *, topic="motionlab/v1/sessions/demo", receipt=True):
        info = client.publish(topic, json.dumps(payload), qos=1)
        info.wait_for_publish(10)
        assert info.is_published()
        if not receipt:
            return
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            value = receipts.get(timeout=max(0.1, deadline - time.monotonic()))
            if value["session_id"] == payload["records"][0]["session_id"]:
                return value
        raise RuntimeError("Persistência não confirmada.")

    state = None
    try:
        state = wait_for(lambda: (s if s["status"] == "ready" else None) if (s := http("/v1/status")[1]) else None)
        assert state["trained_on"] == ["synthetic_simulator"]
        record("api_ready_after_airflow_publication", experiment_id=state["experiment_id"], model_sha256=state["model_sha256"])
        evaluations = http("/v1/evaluations")[1]
        # A coorte real não treina dentro da stack (a coleta é feita com a placa): a API mostra o
        # experimento real versionado em reports/experimento_real, com o mesmo id e hash do repositório.
        real, reference = evaluations["real"], json.loads((ROOT / "reports/experimento_real/manifest.json").read_text(encoding="utf-8"))
        assert real["status"] == "evaluated" and real.get("source") == "versioned_reference" and real["software_only"] is False
        assert real["experiment_id"] == reference["experiment_id"] and real["dataset_sha256"] == reference["dataset_sha256"]
        assert reference["selected_model"] in real["metrics"] and real["experiment_id"] != state["experiment_id"]
        assert evaluations["demo"]["status"] == "evaluated" and evaluations["demo"]["tracking"]["status"] == "logged"
        assert "logistic_regression_baseline" in evaluations["demo"]["metrics"]
        record("evaluations_and_mlflow", models=list(evaluations["demo"]["metrics"]), run_id=evaluations["demo"]["tracking"]["run_id"],
               real=real["experiment_id"])
        orchestration = evaluations["demo"].get("orchestration")
        assert orchestration and orchestration["engine"] == "apache_airflow", "Experimento publicado não registra o DAG de origem."
        airflow_run = json.loads(compose("run", "--rm", "--no-deps", "--entrypoint", "python", "airflow", "/workspace/ops/mlops/inspect_airflow_run.py", orchestration["run_id"]))
        assert airflow_run["state"] == "success" and airflow_run["tasks"] == {
            name: "success" for name in ("configuration", "ingest", "prepare", "new_data", "train", "publish")}
        # Sem a dica do MLflow para assistentes de código: ela grava um caminho local no log da verificação.
        os.environ.setdefault("MLFLOW_DISABLE_AGENT_HINT", "1")
        import mlflow
        tracking = mlflow.MlflowClient(tracking_uri=args.mlflow)
        parent = tracking.get_run(evaluations["demo"]["tracking"]["run_id"])
        assert parent.info.status == "FINISHED" and parent.data.tags["experiment_id"] == state["experiment_id"]
        children = tracking.search_runs([parent.info.experiment_id], filter_string="tags.mlflow.parentRunId = '" + parent.info.run_id + "'")
        # Comparação: um filho por modelo comparado. Baselines e busca ficam em experimentos próprios.
        compared = [m for m in evaluations["demo"]["metrics"] if m not in ("logistic_regression_baseline", "rule_baseline")]
        assert {"knn", "adaboost"} <= set(compared), "KNN/AdaBoost ausentes da comparação."
        assert len(children) == len(compared) and all(r.info.status == "FINISHED" for r in children)
        child_ids = {r.info.run_id for r in children}
        logged_models = [m for m in tracking.search_logged_models(experiment_ids=[parent.info.experiment_id]) if m.source_run_id in child_ids]
        assert len(logged_models) == len(compared)
        baseline = tracking.get_experiment_by_name("MotionLab-demo-baseline")
        baseline_runs = {r.data.tags["mlflow.runName"] for r in tracking.search_runs([baseline.experiment_id])} if baseline else set()
        assert {"logistic_regression_baseline", "rule_baseline"} <= baseline_runs, "Baselines ausentes do experimento próprio."
        search = tracking.get_experiment_by_name("MotionLab-demo-hiperparametros")
        assert search is not None and tracking.search_runs([search.experiment_id]), "Busca de hiperparâmetros não registrada no MLflow."
        record("hyperparameter_search_logged", experiment=search.experiment_id)
        # `producao` é o alias que a tarefa de publicação do DAG move para a versão que serve a API.
        registered = tracking.get_model_version_by_alias("motionlab-gesture-classifier", "producao")
        assert registered.tags.get("experiment_id") == state["experiment_id"], "Model Registry não aponta para o modelo publicado."
        record("model_registry_alias", registered_model="motionlab-gesture-classifier", version=str(registered.version),
               alias="producao")
        record("identified_airflow_run_and_mlflow_children", airflow=airflow_run, finished_mlflow_children=len(children),
               saved_models=len(logged_models), baseline_runs=sorted(baseline_runs))
        with urlopen(args.dashboard + "/", timeout=5) as response:
            page = response.read().decode()
        key = re.search(r'name="motionpet-key" content="([^"]+)"', page).group(1)
        assert http("/api/ml/status", web=True)[1]["model_sha256"] == state["model_sha256"]
        assert http("/api/ml/evaluations", web=True)[1]["demo"]["experiment_id"] == state["experiment_id"]
        record("dashboard_backend_consumes_api", visual_integration="manual_review")
        code, invalid = http("/v1/infer", {"schema_version": 1, "input_origin": "demo", "features": [float("nan")]})
        assert code == 400 and invalid["error"] == "invalid_request"
        record("invalid_http_input_rejected", http_status=code)
        client.connect(args.mqtt_host, args.mqtt_port)
        client.loop_start()
        assert ready.wait(10)
        raw_files = sorted((Path(args.data_root) / "raw/demo").glob("*.jsonl"))
        assert len(raw_files) >= 5
        rows = [json.loads(line) for line in raw_files[0].read_text(encoding="utf-8").splitlines() if line]
        infer_body = {"schema_version": 1, "input_origin": "demo", "samples": [
            {k: r[k] for k in ("ts_ms", "distance_cm", "valid_ultrasonic", "ir_detected")} for r in rows[:512]]}
        code, inferred = http("/v1/infer", infer_body)
        assert code == 200 and inferred["event_gate_applied"] is False and inferred["input_origin"] == "demo"
        proxy_code, proxied = http("/api/ml/infer", infer_body, web=True)
        assert proxy_code == 200 and inferred == proxied
        record("http_inference_and_dashboard_proxy_match", label=inferred["label"], input_origin=inferred["input_origin"], trained_on=inferred["trained_on"])
        payload = {"schema_version": 1, "cohort": "demo", "records": rows}
        before = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in raw_files}
        receipt = publish(payload)
        assert receipt["status"] == "duplicate"
        assert hashlib.sha256(raw_files[0].read_bytes()).hexdigest() == before[raw_files[0].name]
        record("mqtt_duplicate_deduplicated", session_id=receipt["session_id"], dataset_sha256=receipt["dataset_sha256"])
        publish({"schema_version": 1, "cohort": "demo", "records": []}, receipt=False)
        wrong_rows = generate_synthetic_session("wrong_topic_participant", "wrong_topic_" + uuid4().hex[:8], 1001)
        wrong_payload = {"schema_version": 1, "cohort": "demo", "records": [r.to_dict() for r in wrong_rows]}
        publish(wrong_payload, topic="motionlab/v1/sessions/synthetic", receipt=False)
        payload["records"][0]["distance_cm"] = 999.0
        publish(payload, receipt=False)
        time.sleep(2)
        assert {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in (Path(args.data_root) / "raw/demo").glob("*.jsonl")} == before
        assert not list((Path(args.data_root) / "raw").glob("*/" + wrong_rows[0].session_id + ".jsonl"))
        record("invalid_conflicting_and_wrong_topic_mqtt_do_not_change_corpus")
        new_rows = generate_synthetic_session("verify_new_participant", "verify_new_" + uuid4().hex[:8], 999)
        new_payload = {"schema_version": 1, "cohort": "demo", "records": [r.to_dict() for r in new_rows]}
        receipt = publish(new_payload)
        assert receipt["status"] == "persisted" and receipt["dataset_sha256"] == dataset_digest(new_rows)
        def new_prediction():
            items = http("/api/ml/predictions", web=True)[1]["items"]
            return next((p for p in items if p["session_id"] == new_rows[0].session_id), None)
        prediction = wait_for(new_prediction, 30)
        assert prediction["dataset_sha256"] == receipt["dataset_sha256"] and prediction["input_origin"] == "demo"
        record("new_mqtt_session_automatically_reaches_dashboard_backend", session_id=prediction["session_id"], label=prediction["label"], model_sha256=prediction["model_sha256"])
        # A sessão nova não entrou no treino: todas as janelas são classificadas e comparadas com os rótulos.
        assert len(prediction["timeline"]["predicted"]) == prediction["windows"] and prediction["evaluated_windows"] > 0
        assert prediction["seen_in_training"] is False and prediction["window_accuracy"] is not None
        record("every_window_of_new_session_is_classified", windows=prediction["windows"],
               evaluated_windows=prediction["evaluated_windows"], window_accuracy=prediction["window_accuracy"])
        first = wait_for(lambda: (t if t["status"] == "ready" and len(t["samples"]) >= 10 else None) if (t := http("/v1/telemetry")[1]) else None, 30)
        newer = wait_for(lambda: (t if t["status"] == "ready" and t["samples"][-1]["sample_idx"] > first["samples"][-1]["sample_idx"] else None)
                         if (t := http("/v1/telemetry")[1]) else None, 20)
        live = wait_for(lambda: [p for p in http("/v1/predictions")[1]["items"]
                                 if p["scope"] == "live_iot_unlabelled" and p["device_id"] == newer["device_id"]], 30)
        assert live[0]["timeline"]["predicted"] and live[0]["physical_validation"] == "pending"
        record("simulated_device_stream_reaches_api", device_id=newer["device_id"],
               last_sample_idx=newer["samples"][-1]["sample_idx"], live_label=live[0]["label"])
        monitor = http("/v1/monitor")[1]
        states = {s["name"]: s["status"] for s in monitor["services"]}
        assert all(states.get(name) == "up" for name in ("api", "mqtt", "postgres", "mlflow", "airflow", "dashboard")), states
        assert monitor["ingestion"]["telemetry"]["samples_per_second"] > 5 and monitor["model"]["status"] == "ready"
        record("runtime_monitor_reports_services_and_flow", services=states,
               samples_per_second=monitor["ingestion"]["telemetry"]["samples_per_second"],
               unseen_window_accuracy=monitor["inference"]["unseen_window_accuracy"])
        def airflow_health():
            with urlopen(args.airflow + "/api/v2/monitor/health", timeout=8) as response:
                return {name: part["status"] for name, part in json.load(response).items()}
        # O dashboard mostra o mesmo monitor e as mesmas leituras, pelo proxy dele.
        proxied = http("/api/ml/monitor", web=True)[1]
        assert {s["name"]: s["status"] for s in proxied["services"]} == states and 'data-level="ops"' in page
        shown = wait_for(lambda: (t if t["status"] == "ready" and t["prediction"] else None) if (t := http("/api/ml/telemetry", web=True)[1]) else None, 30)
        assert shown["device_id"] == newer["device_id"] and shown["prediction"]["timeline"]["predicted"]
        record("dashboard_shows_runtime_monitoring_and_device_stream", services=len(proxied["services"]), live_label=shown["prediction"]["label"])
        health = airflow_health()
        assert health["scheduler"] == "healthy" and health["dag_processor"] == "healthy", health
        record("airflow_scheduler_and_ui_running", **health)
        # Banco de dados: o que chegou por MQTT está no PostgreSQL, e é de lá que o Airflow lê as sessões.
        session = new_rows[0].session_id
        stored = psql("motionlab", f"select dataset_sha256 || ' ' || samples from labelled_sessions where session_id = '{session}'")
        assert stored == f"{dataset_digest(new_rows)} {len(new_rows)}", stored
        assert int(psql("motionlab", f"select count(*) from labelled_samples where session_id = '{session}'")) == len(new_rows)
        last_id = int(psql("motionlab", "select max(id) from samples"))
        wait_for(lambda: int(psql("motionlab", "select max(id) from samples")) > last_id, 20)
        storage = monitor["ingestion"]["storage"]
        assert storage["engine"] == "postgresql" and storage["status"] == "up" and storage["labelled_sessions"]["demo"]["sessions"] >= 5
        trained = monitor["pipeline"]["last_trained"]["dataset_sha256"]
        snapshot = json.loads((Path(args.data_root) / "pipeline/snapshots" / trained[:16] / "ingestion.json").read_text(encoding="utf-8"))
        assert snapshot["dataset_sha256"] == trained and snapshot["session_source"] == "postgresql", snapshot["session_source"]
        record("mqtt_data_stored_in_postgres_and_read_by_airflow", telemetry_rows=int(psql("motionlab", "select count(*) from samples")),
               labelled_sessions=storage["labelled_sessions"]["demo"]["sessions"], training_snapshot_source=snapshot["session_source"])
        dag_runs = int(psql("airflow", "select count(*) from dag_run where dag_id = 'motionlab_experiment'"))
        experiments = int(psql("mlflow", "select count(*) from experiments"))
        versions = int(psql("mlflow", "select count(*) from model_versions"))
        assert dag_runs >= 1 and experiments >= 3 and versions >= 1, (dag_runs, experiments, versions)
        record("airflow_and_mlflow_metadata_in_postgres", dag_runs=dag_runs, mlflow_experiments=experiments, model_versions=versions)
        if args.faults:
            try:
                compose("restart", "ingest")
                wait_for(lambda: "(healthy)" in compose("ps", "ingest"), 30)
                receipt = publish(new_payload)
                assert receipt["status"] == "duplicate"
                record("consumer_restart_preserves_idempotency")
                compose("stop", "mqtt")
                compose("start", "mqtt")
                wait_for(lambda: "(healthy)" in compose("ps", "mqtt"), 30)
                wait_for(lambda: client.is_connected(), 30)
                receipt = publish(new_payload)
                assert receipt["status"] == "duplicate"
                record("broker_restart_reconnects_consumer")
                compose("stop", "api")
                assert http("/api/ml/status", web=True)[0] == 503
                assert http("/api/live", web=True)[0] == 200
                compose("start", "api")
                wait_for(lambda: http("/api/ml/status", web=True)[0] == 200, 30)
                restored = wait_for(new_prediction, 30)
                assert restored["model_sha256"] == prediction["model_sha256"]
                record("api_failure_and_restart_preserve_dashboard_and_predictions")
                compose("stop", "mlflow")
                assert http("/v1/status")[1]["status"] == "ready"
                wait_for(lambda: {s["name"]: s["status"] for s in http("/v1/monitor")[1]["services"]}.get("mlflow") == "down", 30)
                record("runtime_monitor_detects_stopped_service", service="mlflow")
                compose("start", "mlflow")
                wait_for(lambda: "(healthy)" in compose("ps", "mlflow"), 60)
                record("mlflow_restart_does_not_interrupt_published_inference")
                # Por último, o banco: é o serviço de que mais componentes dependem.
                compose("stop", "postgres")
                assert http("/v1/infer", infer_body)[0] == 200
                wait_for(lambda: (m["ingestion"]["storage"]["status"] == "unavailable" and
                                  {s["name"]: s["status"] for s in m["services"]}.get("postgres") == "down")
                         if (m := http("/v1/monitor")[1]) else None, 45)
                assert http("/v1/status")[1]["status"] == "ready" and http("/api/ml/status", web=True)[0] == 200
                record("database_outage_does_not_stop_inference")
                compose("start", "postgres")
                wait_for(lambda: "(healthy)" in compose("ps", "postgres"), 60)
                wait_for(lambda: http("/v1/monitor")[1]["ingestion"]["storage"]["status"] == "up", 60)
                resumed = int(psql("motionlab", "select max(id) from samples"))
                wait_for(lambda: int(psql("motionlab", "select max(id) from samples")) > resumed, 90)
                # O broker guardou as leituras enquanto o banco esteve fora: a sequência do dispositivo não tem buracos.
                gaps = psql("motionlab", "select count(*) - (max(sample_idx) - min(sample_idx) + 1) from samples "
                                         f"where session_id = '{newer['session_id']}'")
                assert gaps == "0", gaps
                record("database_restart_recovers_ingestion_without_gaps", device_session=newer["session_id"])
                # Airflow e MLflow guardam seus metadados no mesmo banco: os dois voltam sozinhos.
                # Se o agendador encerrou ao perder o banco, o container do Airflow reinicia: pode levar uns minutos.
                wait_for(lambda: all(airflow_health().get(part) == "healthy" for part in ("metadatabase", "scheduler", "dag_processor")), 420)
                wait_for(lambda: {s["name"]: s["status"] for s in http("/v1/monitor")[1]["services"]}.get("airflow") == "up", 60)

                def registry_answers():
                    try:
                        current = tracking.get_model_version_by_alias("motionlab-gesture-classifier", "producao")
                        return str(current.version) == str(registered.version)
                    except Exception:
                        return False
                wait_for(registry_answers, 120)
                record("airflow_and_mlflow_recover_after_database_restart")
            finally:
                # Um check que quebra no meio não pode deixar a stack com serviço parado.
                for service in ("mqtt", "api", "mlflow", "postgres"):
                    try:
                        compose("start", service)
                    except (RuntimeError, OSError, subprocess.SubprocessError):
                        pass
        evidence["status"] = "passed"
    except Exception as exc:
        evidence.update(status="failed", error=f"{type(exc).__name__}: {exc}")
        try:
            # O DAG é agendado: se um retreino terminou no meio, os checks compararam dois modelos.
            if state and http("/v1/status")[1].get("model_sha256") != state["model_sha256"]:
                evidence["hint"] = ("O modelo publicado mudou durante a verificação: um retreino agendado do Airflow "
                                    "terminou no meio. Rode a verificação de novo.")
                print(json.dumps({"hint": evidence["hint"]}, ensure_ascii=False), flush=True)
        except Exception:
            pass
        raise
    finally:
        client.disconnect(); client.loop_stop()
        output.write_text(json.dumps(evidence, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api", default="http://127.0.0.1:8768")
    parser.add_argument("--dashboard", default="http://127.0.0.1:8767")
    parser.add_argument("--mlflow", default="http://127.0.0.1:5000")
    parser.add_argument("--airflow", default="http://127.0.0.1:8080")
    parser.add_argument("--mqtt-host", default="127.0.0.1")
    parser.add_argument("--mqtt-port", type=int, default=1883)
    parser.add_argument("--data-root", default="data/experiments/phase-c/stack")
    parser.add_argument("--compose-file", help="Compose local; na bancada Windows/WSL, caminho visto pelo WSL.")
    parser.add_argument("--docker", choices=("auto", "native", "wsl"), default="auto",
                        help="Como chamar o Docker; auto usa o Docker Desktop no Windows quando existe.")
    parser.add_argument("--output", default="data/experiments/phase-c/integration.json")
    parser.add_argument("--faults", action="store_true")
    verify(parser.parse_args())
