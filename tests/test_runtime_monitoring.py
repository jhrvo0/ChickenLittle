"""Funcionamento em tempo de execução: sondas dos serviços, telemetria, consumidor MQTT e pipeline do Airflow."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import sys
from threading import Thread
import time
import types
from types import SimpleNamespace
from urllib.request import urlopen

import pytest

from ml.collection.synthetic import generate_synthetic_session
from ml.experiment import dataset_digest
from ml.inference_api import create_server
from ml.iot_ingestion import DEVICE_TOPIC, IotStore
from ml.monitoring import StackMonitor, parse_target, probe
from ml.mqtt_ingestion import persist_session
from ml.prediction_worker import PredictionWorker
from ml.preprocessing.windowing import load_raw_records_from_path
from tests.test_iot_ingestion import DEVICE, TOPIC, sample, service

ROOT = Path(__file__).resolve().parents[1]


def serve(service):
    api = create_server(service, port=0)
    thread = Thread(target=api.serve_forever, daemon=True)
    thread.start()

    def stop():
        api.shutdown()
        api.server_close()
        thread.join()
    return f"127.0.0.1:{api.server_port}", stop


def session_payload(participant, session, seed):
    rows = generate_synthetic_session(participant, session, seed)
    return rows, {"schema_version": 1, "cohort": "demo", "records": [r.to_dict() for r in rows]}


# --- sondas dos serviços -------------------------------------------------------------------------

def test_monitor_targets_accept_only_named_http_or_tcp_addresses():
    assert parse_target("mlflow=http://mlflow:5000/health") == ("mlflow", "http://mlflow:5000/health")
    assert parse_target("mqtt=tcp://mqtt:1883") == ("mqtt", "tcp://mqtt:1883")
    for invalid in ("mqtt", "=tcp://mqtt:1883", "mqtt=tcp://mqtt", "mqtt=ftp://mqtt:21", "mqtt=tcp://:1883",
                    "mqtt=tcp://mqtt:porta"):
        with pytest.raises(ValueError, match="Serviço monitorado"):
            parse_target(invalid)


def test_probe_reports_http_tcp_and_stopped_service(service):
    address, stop = serve(service)
    try:
        ok, latency, detail = probe(f"http://{address}/health")
        assert ok is True and latency >= 0 and detail == "HTTP 200"
        assert probe(f"tcp://{address}")[0] is True
        assert probe(f"http://{address}/nao-existe") == (False, None, "HTTP 404")
    finally:
        stop()
    # Serviço parado: aparece como fora do ar, com o motivo, sem lançar exceção.
    ok, latency, detail = probe(f"tcp://{address}", timeout=1.0)
    assert ok is False and latency is None and detail


def test_probe_reads_component_health_reports():
    """O Airflow responde 200 com o agendador parado: a sonda olha o estado de cada componente no corpo."""
    from http.server import BaseHTTPRequestHandler, HTTPServer

    from ml.monitoring import unhealthy_components

    report = {"metadatabase": {"status": "healthy"}, "scheduler": {"status": "healthy", "latest_scheduler_heartbeat": "x"},
              "dag_processor": {"status": "healthy"}}

    class Health(BaseHTTPRequestHandler):
        def log_message(self, *_args): pass

        def do_GET(self):
            body = json.dumps(report).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = HTTPServer(("127.0.0.1", 0), Health)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        url = f"http://127.0.0.1:{server.server_port}/api/v2/monitor/health"
        assert probe(url)[0] is True
        report["scheduler"]["status"] = "unhealthy"
        assert probe(url) == (False, None, "scheduler: unhealthy")
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
    # Só o formato "componente → status" é interpretado; outras respostas valem pelo código HTTP.
    assert unhealthy_components("text/plain", b"OK") == "" and unhealthy_components("application/json", b"nao e json") == ""
    assert unhealthy_components("application/json", b'{"status": "ready", "model_name": "mlp"}') == ""
    assert unhealthy_components("application/json", b"{}") == ""


def test_stack_monitor_tracks_state_changes_and_survives_bad_probes():
    results = {"http://mlflow:5000/health": (True, 3.2, "HTTP 200"),
               "tcp://mqtt:1883": (False, None, "ConnectionRefusedError"),
               "tcp://lento:1": (True, 1.0, "conexão aceita")}
    slow = {"tcp://lento:1"}

    def fake_probe(url, _timeout):
        if url in slow:
            time.sleep(1.5)                      # passa do prazo total da rodada (timeout + 1 s)
        if "quebrado" in url:
            raise RuntimeError("sonda com defeito")
        return results[url]

    monitor = StackMonitor(["mlflow=http://mlflow:5000/health", "mqtt=tcp://mqtt:1883", ("lento", "tcp://lento:1"),
                            ("quebrado", "tcp://quebrado:1")], timeout=0.2, probe_fn=fake_probe)
    try:
        assert {s["status"] for s in monitor.snapshot()} == {"pending"}
        monitor.check_once()
        assert [s["name"] for s in monitor.snapshot()] == ["mlflow", "mqtt", "lento", "quebrado"]
        first = {s["name"]: s for s in monitor.snapshot()}
        assert first["mlflow"]["status"] == "up" and first["mlflow"]["latency_ms"] == 3.2
        assert first["mqtt"]["status"] == "down" and first["mqtt"]["detail"] == "ConnectionRefusedError"
        assert first["lento"]["status"] == "down" and first["lento"]["detail"] == "sem resposta no prazo"
        assert first["quebrado"]["status"] == "down" and first["quebrado"]["detail"] == "RuntimeError"
        results["http://mlflow:5000/health"] = (False, None, "HTTP 503")
        results["tcp://mqtt:1883"] = (True, 0.8, "conexão aceita")
        slow.clear()
        monitor.check_once()
        second = {s["name"]: s for s in monitor.snapshot()}
        assert [second[name]["status"] for name in ("mlflow", "mqtt", "lento", "quebrado")] == ["down", "up", "up", "down"]
        # `since_iso` marca a última mudança de estado; quem não mudou mantém o instante anterior.
        for name in ("mlflow", "mqtt", "lento"):
            assert second[name]["since_iso"] > first[name]["since_iso"]
        assert second["quebrado"]["since_iso"] == first["quebrado"]["since_iso"]
        assert second["quebrado"]["checked_at_iso"] > first["quebrado"]["checked_at_iso"]
    finally:
        monitor.close()


def test_stack_monitor_runs_in_background_and_stops_on_close():
    monitor = StackMonitor(["mqtt=tcp://mqtt:1883"], interval=0.05, timeout=0.2,
                           probe_fn=lambda _url, _timeout: (True, 1.0, "conexão aceita")).start()
    try:
        deadline = time.monotonic() + 5
        while monitor.snapshot()[0]["status"] == "pending" and time.monotonic() < deadline:
            time.sleep(0.01)
        assert monitor.snapshot()[0]["status"] == "up"
    finally:
        monitor.close()
    monitor._thread.join(timeout=5)
    assert not monitor._thread.is_alive()


# --- telemetria por amostra ----------------------------------------------------------------------

def test_telemetry_stats_and_pruning_keep_only_the_newest_samples(tmp_path):
    store = IotStore(tmp_path / "telemetry.sqlite3")
    assert store.stats() == {"samples": 0, "devices": 0, "sessions": 0, "last_received_at_iso": None,
                             "samples_per_second": 0.0, "dropped_total": 0}
    for idx in range(30):
        store.persist(TOPIC, sample(idx, dropped_total=idx // 10))
    other = "esp32_112233445566"
    store.persist(DEVICE_TOPIC + other + "/samples",
                  sample(0, device_id=other, session_id="boot_fedcba9876543210", dropped_total=5))
    stats = store.stats(window_s=60)
    assert (stats["samples"], stats["devices"], stats["sessions"]) == (31, 2, 2)
    assert stats["samples_per_second"] == round(31 / 60, 2) and stats["last_received_at_iso"]
    assert stats["dropped_total"] == 2 + 5           # o maior contador de perdas de cada sessão
    with pytest.raises(ValueError, match="positivo"):
        store.prune(0)
    assert store.prune(31) == 0 and store.prune(100) == 0
    assert store.prune(10) == 21
    # Ficam as dez leituras que chegaram por último: nove do primeiro dispositivo e a do segundo.
    kept = sorted((rows[0]["device_id"], [r["sample_idx"] for r in rows]) for rows in store.latest_windows())
    assert kept == [(other, [0]), (DEVICE, list(range(21, 30)))]
    assert store.stats()["samples"] == 10


def test_telemetry_endpoint_serves_the_latest_device_readings(service, tmp_path):
    assert service.telemetry()["status"] == "pending"            # API sem banco de telemetria
    service.iot_db = tmp_path / "telemetry.sqlite3"
    assert service.telemetry()["samples"] == [] and not service.iot_db.exists()   # consultar não cria o banco
    store = IotStore(service.iot_db)
    for idx in range(30):
        store.persist(TOPIC, sample(idx, **({"distance_cm": -1, "valid_ultrasonic": False} if idx == 12 else {})))
    address, stop = serve(service)
    try:
        with urlopen(f"http://{address}/v1/telemetry", timeout=5) as response:
            telemetry = json.load(response)
    finally:
        stop()
    assert telemetry["status"] == "ready" and telemetry["device_id"] == DEVICE
    assert telemetry["input_origin"] == "synthetic" and telemetry["physical_validation"] == "pending"
    assert [s["sample_idx"] for s in telemetry["samples"]] == list(range(30))
    # Leitura sem eco chega como ausente, e não como distância -1.
    assert telemetry["samples"][12] == {"sample_idx": 12, "ts_ms": sample(12)["ts_ms"], "distance_cm": None,
                                        "valid_ultrasonic": False, "ir_detected": False}
    assert telemetry["samples"][13]["distance_cm"] == sample(13)["distance_cm"]
    assert [s["sample_idx"] for s in service.telemetry(limit=10)["samples"]] == list(range(20, 30))
    service.iot_db = tmp_path / "corrompido.sqlite3"
    service.iot_db.write_bytes(b"not a database")
    assert service.telemetry()["status"] == "invalid"


def test_monitor_endpoint_reports_services_ingestion_and_inference(service, tmp_path):
    service.raw_root, service.iot_db = tmp_path / "raw", tmp_path / "telemetry.sqlite3"
    service.monitor = StackMonitor(["mqtt=tcp://mqtt:1883", "mlflow=http://mlflow:5000/health"], timeout=0.2,
                                   probe_fn=lambda url, _timeout: (True, 1.0, "conexão aceita") if url.startswith("tcp")
                                   else (False, None, "ConnectionRefusedError"))
    try:
        empty = service.monitor_summary()
        assert [(s["name"], s["status"]) for s in empty["services"]] == [("api", "up"), ("mqtt", "pending"), ("mlflow", "pending")]
        # Fora do Docker a telemetria fica em SQLite; o banco da aplicação (PostgreSQL) só existe na stack.
        assert empty["ingestion"] == {"labelled_sessions": {"real": 0, "synthetic": 0, "demo": 0},
                                      "last_session_at_iso": None, "telemetry": None,
                                      "storage": {"engine": "sqlite", "status": None, "labelled_sessions": None}}
        assert empty["inference"]["sessions_predicted"] == 0 and empty["inference"]["window_accuracy"] is None
        assert empty["inference"]["unseen_window_accuracy"] is None

        _, payload = session_payload("new_simulated_participant", "new_session", 900)
        persist_session(payload, service.raw_root)
        store = IotStore(service.iot_db)
        for idx in range(20):
            store.persist(TOPIC, sample(idx))
        PredictionWorker(service, service.raw_root, tmp_path / "predictions.json", iot_db=service.iot_db).tick()
        service.monitor.check_once()
        address, stop = serve(service)
        try:
            with urlopen(f"http://{address}/v1/monitor", timeout=5) as response:
                monitor = json.load(response)
        finally:
            stop()
    finally:
        service.monitor.close()
    assert {s["name"]: s["status"] for s in monitor["services"]} == {"api": "up", "mqtt": "up", "mlflow": "down"}
    assert monitor["model"]["status"] == "ready" and monitor["uptime_s"] >= 0
    assert monitor["ingestion"]["labelled_sessions"]["demo"] == 1 and monitor["ingestion"]["last_session_at_iso"]
    assert monitor["ingestion"]["telemetry"]["samples"] == 20 and monitor["ingestion"]["telemetry"]["devices"] == 1
    inference = monitor["inference"]
    assert inference["sessions_predicted"] == 1 and inference["live_devices"] == 1 and inference["errors"] == 0
    assert inference["evaluated_windows"] > 0 and 0 <= inference["window_accuracy"] <= 1
    assert inference["last_prediction_at_iso"]
    # O modelo de regras não tem sessões de treino: toda sessão conta como nova.
    assert inference["unseen_sessions"] == 1 and inference["unseen_windows"] == inference["evaluated_windows"]
    assert monitor["pipeline"] == {"published_at_iso": None, "last_trained": None}
    assert monitor["physical_validation"] == "pending"


def test_live_device_prediction_carries_a_timeline_of_recent_windows(service, tmp_path):
    from ml.iot_ingestion import predict_iot_windows
    store = IotStore(tmp_path / "telemetry.sqlite3")
    for idx in range(41):
        store.persist(TOPIC, sample(idx))
    item = predict_iot_windows(store, service)[0]
    timeline, stride = item["timeline"], service.bundle.preprocessing_config.stride
    assert item["class_names"] == list(service.bundle.class_names)
    assert len(timeline["t_ms"]) == len(timeline["predicted"]) == len(timeline["confidence"]) == (41 - 10) // stride + 1
    # As janelas terminam na leitura mais nova e recuam de `stride` em `stride`, como no treino.
    assert timeline["t_ms"][-1] == item["window_end_ts_ms"] == sample(40)["ts_ms"]
    assert timeline["t_ms"] == [sample(idx)["ts_ms"] for idx in range(40, 8, -stride)][::-1]
    assert item["label"] == item["class_names"][timeline["predicted"][-1]]
    assert "expected" not in timeline                # telemetria não tem rótulo: nada a comparar


def test_telemetry_endpoint_carries_the_live_classification_of_the_device(service, tmp_path):
    """O painel de operação desenha as leituras e, na mesma resposta, a classe prevista em cada janela."""
    service.iot_db = tmp_path / "telemetry.sqlite3"
    store = IotStore(service.iot_db)
    for idx in range(41):
        store.persist(TOPIC, sample(idx))
    assert service.telemetry()["prediction"] is None             # o worker ainda não classificou este dispositivo
    PredictionWorker(service, None, tmp_path / "predictions.json", iot_db=service.iot_db).tick()
    telemetry = service.telemetry()
    prediction = telemetry["prediction"]
    assert prediction["label"] in prediction["class_names"] and 0 <= prediction["confidence"] <= 1
    assert prediction["model_sha256"] == service.model_sha256 and prediction["window_end_ts_ms"] == telemetry["samples"][-1]["ts_ms"]
    # A linha do tempo usa o relógio do dispositivo, o mesmo das leituras: as duas se alinham no gráfico.
    assert set(prediction["timeline"]["t_ms"]) <= {s["ts_ms"] for s in telemetry["samples"]}
    # Outro boot do mesmo dispositivo passa a ser o atual: a previsão do boot anterior não é reaproveitada.
    for idx in range(3):
        store.persist(TOPIC, sample(idx, session_id="boot_novo"))
    assert service.telemetry()["session_id"] == "boot_novo" and service.telemetry()["prediction"] is None


def test_only_the_latest_boot_of_a_device_is_reported_as_live(service, tmp_path):
    from ml.iot_ingestion import predict_iot_windows
    store = IotStore(tmp_path / "telemetry.sqlite3")
    for session in ("boot_antigo", sample()["session_id"]):
        for idx in range(20):
            store.persist(TOPIC, sample(idx, session_id=session))
    assert [item["session_id"] for item in predict_iot_windows(store, service)] == [sample()["session_id"]]
    # Um boot novo, ainda sem uma janela completa, não traz de volta a previsão do boot anterior.
    for idx in range(3):
        store.persist(TOPIC, sample(idx, session_id="boot_novo"))
    assert predict_iot_windows(store, service) == []


# --- consumidor MQTT -----------------------------------------------------------------------------

def test_consumer_summarises_device_receipts_and_prunes_telemetry(monkeypatch, tmp_path, capsys):
    import paho.mqtt.client as mqtt

    from ml.mqtt_ingestion import consume

    pruned, messages = [], [0]
    monkeypatch.setattr(IotStore, "persist", lambda _self, _topic, payload, **_options: {
        "status": "persisted", "device_id": payload["device_id"], "session_id": payload["session_id"],
        "sample_idx": payload["sample_idx"], "scope": "unlabelled_telemetry"})
    monkeypatch.setattr(IotStore, "prune", lambda _self, max_rows: pruned.append(max_rows) or 7)

    class FakeClient:
        def __init__(self, *_args, **_kwargs):
            self.acks = 0

        def reconnect_delay_set(self, **_kwargs): pass
        def max_inflight_messages_set(self, _n): pass
        def max_queued_messages_set(self, _n): pass
        def connect_async(self, *_args): pass
        def disconnect(self): pass

        def ack(self, _mid, _qos):
            self.acks += 1

        def loop_forever(self, **_kwargs):
            for idx in range(messages[0]):
                self.on_message(self, None, SimpleNamespace(topic=TOPIC, payload=json.dumps(sample(idx)).encode(),
                                                            qos=1, mid=idx, retain=False))
            assert self.acks == messages[0]          # toda leitura é confirmada ao broker, com ou sem recibo impresso

    monkeypatch.setattr(mqtt, "Client", FakeClient)
    monkeypatch.delenv("MOTIONLAB_MQTT_USERNAME", raising=False)
    monkeypatch.delenv("MOTIONLAB_MQTT_PASSWORD", raising=False)
    options = {"allow_devices": True, "iot_db": tmp_path / "iot.sqlite3"}

    messages[0] = 2000
    consume("localhost", 1883, tmp_path / "raw", iot_max_samples=1500, device_receipts="summary", **options)
    lines = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    summaries = [line for line in lines if line["status"] == "device_samples"]
    assert [s["last_sample_idx"] for s in summaries] == [499, 999, 1499, 1999] and summaries[-1]["persisted"] == 2000
    assert not [line for line in lines if line.get("scope") == "unlabelled_telemetry"]      # nenhum recibo por leitura
    assert pruned == [1500] and {"status": "telemetry_pruned", "removed": 7, "kept": 1500} in lines

    # Padrão: um recibo por leitura e nenhuma limpeza, como antes.
    messages[0] = 3
    consume("localhost", 1883, tmp_path / "raw", **options)
    lines = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert [line["sample_idx"] for line in lines if line.get("scope") == "unlabelled_telemetry"] == [0, 1, 2]
    assert pruned == [1500]
    with pytest.raises(ValueError, match="Recibos de dispositivo"):
        consume("localhost", 1883, tmp_path / "raw", device_receipts="nenhum", **options)


def test_each_demo_publication_records_new_sessions_of_the_same_participants(monkeypatch):
    import paho.mqtt.client as mqtt

    from ml.mqtt_ingestion import publish_demo
    from ml.schemas import RawSampleRecord

    sent = []

    class FakeClient:
        def __init__(self, *_args, **_kwargs): pass
        def reconnect_delay_set(self, **_kwargs): pass
        def max_inflight_messages_set(self, _n): pass
        def max_queued_messages_set(self, _n): pass
        def connect(self, *_args): pass
        def disconnect(self): pass
        def loop_stop(self): pass
        def subscribe(self, *_args, **_kwargs): return mqtt.MQTT_ERR_SUCCESS, 1

        def loop_start(self):
            self.on_connect(self, None, None, None, None)
            self.on_subscribe(self, None, 1, [], None)

        def publish(self, _topic, payload, qos, retain):
            records = json.loads(payload)["records"]
            sent.append(records)
            rows = [RawSampleRecord.from_dict(r) for r in records]
            receipt = {"status": "persisted", "session_id": rows[0].session_id, "dataset_sha256": dataset_digest(rows)}
            self.on_message(self, None, SimpleNamespace(payload=json.dumps(receipt).encode()))   # o consumidor confirma
            return SimpleNamespace(wait_for_publish=lambda timeout=None: None, is_published=lambda: True)

    monkeypatch.setattr(mqtt, "Client", FakeClient)
    monkeypatch.delenv("MOTIONLAB_MQTT_USERNAME", raising=False)
    monkeypatch.delenv("MOTIONLAB_MQTT_PASSWORD", raising=False)

    def readings(records):
        return [(r["ts_ms"], r["distance_cm"], r["label"]) for r in records]

    publish_demo("broker", 1883)
    publish_demo("broker", 1883)
    first, second = sent[:5], sent[5:10]
    people = [f"demo_p{i:02d}" for i in range(1, 6)]
    assert [s[0]["participant_id"] for s in first] == [s[0]["participant_id"] for s in second] == people
    assert not {s[0]["session_id"] for s in first} & {s[0]["session_id"] for s in second}
    # Lotes diferentes trazem gravações diferentes da mesma pessoa, e não a mesma gravação com outro nome.
    for before, after in zip(first, second):
        assert readings(before) != readings(after)
    # Com o lote informado, as leituras se repetem: o conteúdo depende só da seed e do lote.
    publish_demo("broker", 1883, batch="0000beef")
    publish_demo("broker", 1883, batch="0000beef")
    assert [readings(s) for s in sent[10:15]] == [readings(s) for s in sent[15:20]]
    assert sent[10][0]["session_id"] == "mqtt_demo_p01_42_0000beef"


# --- pipeline de dados no Airflow ----------------------------------------------------------------

@pytest.fixture
def pipeline(monkeypatch, tmp_path):
    """Carrega o DAG com um Airflow de mentira e devolve as funções das tarefas e as dependências.

    O Airflow só existe na imagem Docker. As tarefas são funções Python comuns: aqui elas rodam
    direto, e as chamadas que montam o DAG registram quem depende de quem.
    """
    functions, upstream, options, task_options, conf = {}, {}, {}, {}, {}

    class Node:
        def __init__(self, name):
            self.name = name

        def __rshift__(self, other):
            upstream[other.name].add(self.name)
            return other

    def register(function, **operator_options):
        functions[function.__name__] = function
        task_options[function.__name__] = operator_options

        def wire(*arguments):
            upstream.setdefault(function.__name__, set()).update(a.name for a in arguments if isinstance(a, Node))
            return Node(function.__name__)
        return wire

    class Task:
        def __call__(self, function):
            return register(function)

        def external_python(self, **operator_options):
            return lambda function: register(function, **operator_options)

        def short_circuit(self, function):
            return register(function)

    def dag(**dag_options):
        options.update(dag_options)
        return lambda function: function

    sdk = types.ModuleType("airflow.sdk")
    sdk.dag, sdk.task = dag, Task()
    sdk.get_current_context = lambda: {"dag_run": SimpleNamespace(conf=dict(conf), run_id="manual__teste")}
    monkeypatch.setitem(sys.modules, "airflow", types.ModuleType("airflow"))
    monkeypatch.setitem(sys.modules, "airflow.sdk", sdk)
    monkeypatch.setenv("MOTIONLAB_DAG_SCHEDULE", "*/15 * * * *")
    monkeypatch.setenv("MOTIONLAB_DATA_ROOT", str(tmp_path / "data"))
    monkeypatch.setenv("MOTIONLAB_BOOTSTRAP_DIR", str(ROOT / "data/bootstrap"))
    spec = importlib.util.spec_from_file_location("motionlab_experiment_dag", ROOT / "ops/mlops/dags/motionlab_experiment.py")
    spec.loader.exec_module(importlib.util.module_from_spec(spec))
    return SimpleNamespace(run=functions, upstream=upstream, options=options, task_options=task_options, conf=conf,
                           data=tmp_path / "data")


def test_dag_orders_ingestion_preparation_training_and_publication(pipeline):
    assert pipeline.upstream == {"configuration": set(), "ingest": {"configuration"}, "prepare": {"ingest"},
                                 "new_data": {"prepare"}, "train": {"prepare", "new_data"}, "publish": {"train"}}
    # Agendado, sem execuções retroativas e sem duas execuções ao mesmo tempo.
    assert pipeline.options["schedule"] == "*/15 * * * *"
    assert pipeline.options["catchup"] is False and pipeline.options["max_active_runs"] == 1
    assert pipeline.run["new_data"]({"changed": True}) is True and pipeline.run["new_data"]({"changed": False}) is False
    # Treino e publicação dependem do MLflow: repetem sozinhos depois de uma falha passageira.
    for name in ("train", "publish"):
        assert pipeline.task_options[name]["retries"] == 2 and pipeline.task_options[name]["retry_delay"].total_seconds() == 60
    assert "retries" not in pipeline.task_options["ingest"] and "retries" not in pipeline.task_options["prepare"]


def test_dag_ingests_bootstrap_and_mqtt_sessions_into_an_immutable_snapshot(pipeline):
    for index in range(2):
        persist_session(session_payload(f"mqtt_participant_{index}", f"mqtt_session_{index}", 500 + index)[1],
                        pipeline.data / "raw")
    spec = pipeline.run["configuration"]()
    assert spec["cohort"] == "demo" and spec["force"] is False and spec["airflow_run_id"] == "manual__teste"
    ingested = pipeline.run["ingest"](spec)
    snapshot = Path(ingested["raw_dir"])
    assert snapshot.parent == pipeline.data / "pipeline/snapshots" and snapshot.name == ingested["dataset_sha256"][:16]
    assert sorted(p.name for p in snapshot.iterdir()) == [
        "bootstrap-motionlab_bootstrap.csv", "ingestion.json",
        "mqtt_sessions-mqtt_session_0.jsonl", "mqtt_sessions-mqtt_session_1.jsonl"]
    record = json.loads((snapshot / "ingestion.json").read_text(encoding="utf-8"))
    assert record["dataset_sha256"] == ingested["dataset_sha256"] and record["cohort"] == "demo"
    assert record["sources"]["bootstrap"] == {"files": 1, "records": 4303, "sessions": 24, "participants": 12}
    assert record["sources"]["mqtt_sessions"]["files"] == 2 and record["sources"]["mqtt_sessions"]["participants"] == 2
    assert (record["sessions"], record["participants"]) == (26, 14)
    assert record["records"] == 4303 + record["sources"]["mqtt_sessions"]["records"]
    # O nome do snapshot é o hash do que ele contém: quem treina a partir dele reproduz o mesmo hash.
    assert dataset_digest(load_raw_records_from_path(snapshot)) == ingested["dataset_sha256"]

    # Sem dados novos, a ingestão devolve o mesmo snapshot sem regravar nada.
    stamp = (snapshot / "ingestion.json").stat().st_mtime_ns
    assert pipeline.run["ingest"](spec) == ingested
    assert (snapshot / "ingestion.json").stat().st_mtime_ns == stamp and len(list(snapshot.parent.iterdir())) == 1

    # Uma sessão nova por MQTT gera outro snapshot; o anterior fica intacto.
    persist_session(session_payload("mqtt_participant_9", "mqtt_session_9", 509)[1], pipeline.data / "raw")
    newer = pipeline.run["ingest"](spec)
    assert newer["dataset_sha256"] != ingested["dataset_sha256"]
    assert sorted(p.name for p in snapshot.parent.iterdir()) == sorted([snapshot.name, Path(newer["raw_dir"]).name])
    assert (snapshot / "ingestion.json").stat().st_mtime_ns == stamp


def test_dag_prepares_features_and_skips_training_without_new_data(pipeline):
    ingested = pipeline.run["ingest"](pipeline.run["configuration"]())
    prepared = pipeline.run["prepare"](ingested)
    features = Path(prepared["features_csv"])
    assert features.parent == pipeline.data / "pipeline/prepared" and features.is_file()
    assert features.name == ingested["dataset_sha256"][:16] + "-windows.csv" and prepared["windows"] > 500
    preparation = json.loads(features.with_name(ingested["dataset_sha256"][:16] + "-preparation.json").read_text(encoding="utf-8"))
    assert preparation["dataset_sha256"] == ingested["dataset_sha256"]
    assert (preparation["samples"], preparation["windows"]) == (4303, prepared["windows"])
    # Primeira execução: nenhum modelo foi treinado com estes dados.
    assert prepared["changed"] is True
    marker = pipeline.data / "pipeline/last_trained.json"
    marker.write_text(json.dumps({"dataset_sha256": ingested["dataset_sha256"], "cohort": "demo"}), encoding="utf-8")
    assert pipeline.run["prepare"](ingested)["changed"] is False          # mesmos dados do último modelo publicado
    assert pipeline.run["prepare"]({**ingested, "force": True})["changed"] is True
    marker.write_text(json.dumps({"dataset_sha256": "0" * 64, "cohort": "demo"}), encoding="utf-8")
    assert pipeline.run["prepare"](ingested)["changed"] is True           # chegaram dados depois do último treino


def test_dag_keeps_the_simulated_bootstrap_out_of_the_real_cohort(pipeline):
    pipeline.conf.update(cohort="real", force=True)
    spec = pipeline.run["configuration"]()
    assert spec["cohort"] == "real" and spec["force"] is True
    with pytest.raises(ValueError, match="Nenhum dado para ingerir"):
        pipeline.run["ingest"](spec)
    assert not (pipeline.data / "pipeline/snapshots").exists()
    pipeline.conf.update(cohort="outra")
    with pytest.raises(ValueError, match="cohort inválida"):
        pipeline.run["configuration"]()
