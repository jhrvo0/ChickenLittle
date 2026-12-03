"""Banco de dados da aplicação (PostgreSQL): telemetria e sessões rotuladas.

Os testes que falam com o banco só rodam quando `MOTIONLAB_TEST_POSTGRES_URL` aponta para um
PostgreSQL descartável, por exemplo:

    docker run --rm -d --name motionlab-pgtest -e POSTGRES_PASSWORD=teste -p 127.0.0.1:55432:5432 postgres:17.12-alpine
    MOTIONLAB_TEST_POSTGRES_URL=postgresql://postgres:teste@127.0.0.1:55432/postgres python -m pytest tests/test_database.py

Cada teste usa um schema próprio, apagado no fim. Sem a variável, eles são pulados; o caminho
completo (MQTT → banco → Airflow) é conferido na stack por `ops/mlops/verify_stack.py`.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import json
import os
from pathlib import Path
from uuid import uuid4

import pytest

from ml.collection.synthetic import generate_synthetic_session
from ml.database import LabelledSessionStore, PostgresIotStore, StoreError, is_database_url, redact
from ml.experiment import dataset_digest
from ml.iot_ingestion import DEVICE_TOPIC, IotStore, open_iot_reader, open_iot_store
from ml.mqtt_ingestion import persist_session
from tests.test_iot_ingestion import DEVICE, TOPIC, sample, service
from tests.test_runtime_monitoring import pipeline

POSTGRES = os.environ.get("MOTIONLAB_TEST_POSTGRES_URL")
needs_postgres = pytest.mark.skipif(not POSTGRES, reason="defina MOTIONLAB_TEST_POSTGRES_URL para testar com um PostgreSQL real")


def test_database_url_is_recognised_and_never_printed_with_the_password():
    url = "postgresql://motionlab:segredo@postgres:5432/motionlab"
    assert is_database_url(url) and is_database_url("postgres://u:p@h/db")
    assert not is_database_url("data/iot/telemetry.sqlite3") and not is_database_url(Path("data/iot")) and not is_database_url(None)
    assert redact(url) == "postgresql://motionlab@postgres:5432/motionlab" and "segredo" not in PostgresIotStore(url).name
    with pytest.raises(ValueError, match="postgresql://"):
        PostgresIotStore("sqlite:///x.db")


def test_telemetry_store_is_chosen_by_target(tmp_path):
    assert isinstance(open_iot_store(tmp_path / "t.sqlite3"), IotStore)
    assert isinstance(open_iot_store("postgresql://u:p@127.0.0.1:1/db"), PostgresIotStore)     # não conecta ao abrir
    # Quem só lê: sem destino, ou com o arquivo SQLite ainda inexistente, não há telemetria (e nada é criado).
    assert open_iot_reader(None) is None and open_iot_reader(tmp_path / "ausente.sqlite3") is None
    assert not (tmp_path / "ausente.sqlite3").exists()
    assert isinstance(open_iot_reader(tmp_path / "t.sqlite3"), IotStore)


def test_unreachable_database_is_reported_without_breaking_inference(service, tmp_path):
    """Banco fora do ar: a API continua respondendo e o worker segue com as sessões rotuladas."""
    pytest.importorskip("psycopg2")      # o driver não existe para Windows ARM64; lá só os containers usam o banco
    from ml.prediction_worker import PredictionWorker
    import time
    down = "postgresql://motionlab:segredo@127.0.0.1:9/motionlab"       # porta 9: nada escuta
    with pytest.raises(StoreError) as failure:
        next(PostgresIotStore(down).latest_windows())
    assert isinstance(failure.value, OSError) and "segredo" not in str(failure.value)
    # Depois da primeira falha, as consultas seguintes respondem na hora, sem esperar de novo pelo banco.
    started = time.monotonic()
    with pytest.raises(StoreError, match="aguardando"):
        PostgresIotStore(down).stats()
    assert time.monotonic() - started < 0.5
    service.iot_db = service.database_url = down
    assert service.telemetry()["status"] == "unavailable"
    ingestion = service.monitor_summary()["ingestion"]
    assert ingestion["telemetry"] == {"status": "unavailable"}
    assert ingestion["storage"] == {"engine": "postgresql", "status": "unavailable", "labelled_sessions": None}
    rows = generate_synthetic_session("p", "sessao_local", 7)
    persist_session({"schema_version": 1, "cohort": "demo", "records": [r.to_dict() for r in rows]}, tmp_path / "raw")
    PredictionWorker(service, tmp_path / "raw", tmp_path / "predictions.json", iot_db=down).tick()
    predictions = service.predictions()
    assert [p["session_id"] for p in predictions["items"]] == ["sessao_local"]
    assert predictions["errors"] == [{"cohort": "iot", "file": "postgresql", "error": "StoreError"}]
    assert service.status()["status"] == "ready"


@pytest.fixture
def database():
    """URL de um schema novo no PostgreSQL de teste, removido ao final."""
    import psycopg2
    schema = "teste_" + uuid4().hex[:12]
    with psycopg2.connect(POSTGRES) as connection, connection.cursor() as cursor:
        cursor.execute(f"CREATE SCHEMA {schema}")
    separator = "&" if "?" in POSTGRES else "?"
    yield f"{POSTGRES}{separator}options=-csearch_path%3D{schema}"
    with psycopg2.connect(POSTGRES) as connection, connection.cursor() as cursor:
        cursor.execute(f"DROP SCHEMA {schema} CASCADE")


@needs_postgres
def test_postgres_telemetry_keeps_the_guarantees_of_the_sqlite_store(database):
    store = PostgresIotStore(database, persistent=True)
    assert store.stats() == {"samples": 0, "devices": 0, "sessions": 0, "last_received_at_iso": None,
                             "samples_per_second": 0.0, "dropped_total": 0}
    assert list(store.latest_windows()) == []
    # Chegada fora de ordem, reenvio e reinício do consumidor.
    for idx in (0, 2, 1):
        assert store.persist(TOPIC, sample(idx))["status"] == "persisted"
    assert store.persist(TOPIC, sample(1))["status"] == "duplicate"
    assert PostgresIotStore(database).persist(TOPIC, sample(2))["status"] == "duplicate"
    with pytest.raises(ValueError, match="Conflito IoT"):
        store.persist(TOPIC, sample(1, distance_cm=99.0))
    with pytest.raises(ValueError, match="Origem alterada"):
        store.persist(TOPIC, sample(3, data_origin="real_hardware"), allow_physical=True)
    with pytest.raises(ValueError, match="Ordem temporal"):
        store.persist(TOPIC, sample(3, ts_ms=sample(1)["ts_ms"]))          # relógio voltou em relação à leitura 2
    # Uma falha de validação desfaz a transação e a conexão persistente continua utilizável.
    assert store.persist(TOPIC, sample(3, **{"distance_cm": -1, "valid_ultrasonic": False}))["status"] == "persisted"
    window = next(store.latest_windows())
    assert [s["sample_idx"] for s in window] == [0, 1, 2, 3] and window[3]["distance_cm"] == -1.0
    assert window[:3] == [dict(sample(i), distance_cm=float(sample(i)["distance_cm"])) for i in range(3)]
    # Lacuna de transporte: a janela nunca atravessa leituras perdidas.
    store.persist(TOPIC, sample(6))
    assert [s["sample_idx"] for s in next(store.latest_windows())] == [6]
    # A coluna tipada guarda NULL quando não houve eco, para as consultas SQL não somarem -1.
    with store.transaction() as db:
        db.execute("SELECT sample_idx, distance_cm, valid_ultrasonic FROM samples ORDER BY sample_idx")
        assert db.fetchall() == [(0, 40.0, True), (1, 39.0, True), (2, 38.0, True), (3, None, False), (6, 34.0, True)]
    store.close()


@needs_postgres
def test_postgres_telemetry_stats_pruning_and_concurrent_writers(database):
    store = PostgresIotStore(database, persistent=True)
    for idx in range(30):
        store.persist(TOPIC, sample(idx, dropped_total=idx // 10))
    other = "esp32_112233445566"
    store.persist(DEVICE_TOPIC + other + "/samples", sample(0, device_id=other, session_id="boot_fedcba9876543210", dropped_total=5))
    stats = store.stats(window_s=60)
    assert (stats["samples"], stats["devices"], stats["sessions"]) == (31, 2, 2)
    assert stats["samples_per_second"] == round(31 / 60, 2) and stats["last_received_at_iso"].endswith("+00:00")
    assert stats["dropped_total"] == 2 + 5
    # Sessões da mais recente para a mais antiga, como no SQLite.
    assert [rows[0]["device_id"] for rows in store.latest_windows()] == [other, DEVICE]
    assert [len(rows) for rows in store.latest_windows(limit=10)] == [1, 10]
    with pytest.raises(ValueError, match="positivo"):
        store.prune(0)
    assert store.prune(31) == 0 and store.prune(10) == 21
    kept = sorted((rows[0]["device_id"], [r["sample_idx"] for r in rows]) for rows in store.latest_windows())
    assert kept == [(other, [0]), (DEVICE, list(range(21, 30)))]
    store.close()

    # Dois consumidores gravando a mesma chave com conteúdos diferentes: um grava, o outro recebe conflito.
    def write(value):
        try:
            return PostgresIotStore(database).persist(TOPIC, sample(40, distance_cm=50.0 + value, dropped_total=4))["status"]
        except ValueError:
            return "conflict"
    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(write, (0, 1))) == ["conflict", "persisted"]


@needs_postgres
def test_live_inference_reads_the_device_stream_from_postgres(database, service, tmp_path):
    from ml.prediction_worker import PredictionWorker
    store = PostgresIotStore(database, persistent=True)
    for idx in range(20):
        store.persist(TOPIC, sample(idx))
    store.close()
    service.iot_db = service.database_url = database
    telemetry = service.telemetry()
    assert telemetry["status"] == "ready" and [s["sample_idx"] for s in telemetry["samples"]] == list(range(20))
    PredictionWorker(service, None, tmp_path / "predictions.json", iot_db=database).tick()
    item = service.predictions()["items"][0]
    direct = service.infer({"schema_version": 1, "input_origin": "synthetic", "samples": [sample(i) for i in range(20)]})
    assert item["scope"] == "live_iot_unlabelled" and item["probabilities"] == direct["probabilities"]
    ingestion = service.monitor_summary()["ingestion"]
    assert ingestion["telemetry"]["samples"] == 20
    assert ingestion["storage"] == {"engine": "postgresql", "status": "up", "labelled_sessions": {}}


@needs_postgres
def test_labelled_sessions_round_trip_through_postgres_with_the_same_hash(database, tmp_path):
    store = LabelledSessionStore(database, persistent=True)
    assert store.load("demo") == {} and store.summary() == {} and store.session_ids() == set()
    sessions = {}
    for index in range(3):
        rows = generate_synthetic_session(f"pessoa_{index}", f"sessao_{index}", 100 + index)
        if index == 0:
            rows = [replace(r, capture_segment=1 if r.sample_idx < 30 else 2) for r in rows]
        receipt = persist_session({"schema_version": 1, "cohort": "demo", "records": [r.to_dict() for r in rows]}, tmp_path / "raw")
        sessions[rows[0].session_id] = receipt["dataset_sha256"]
    path = tmp_path / "raw/demo/sessao_0.jsonl"
    assert store.record_file(path, "demo") == {"status": "persisted", "session_id": "sessao_0", "dataset_sha256": sessions["sessao_0"]}
    assert store.record_file(path, "demo")["status"] == "duplicate"
    # O banco pode ter sido recriado enquanto os arquivos ficaram: a importação traz só o que falta.
    assert store.backfill(tmp_path / "raw") == 2 and store.backfill(tmp_path / "raw") == 0
    assert store.session_ids("demo") == set(sessions) and store.session_ids("real") == set()
    loaded = store.load("demo")
    assert {r.capture_segment for r in loaded["sessao_0"]} == {1, 2}
    assert all(r.capture_segment is None for r in loaded["sessao_1"])
    # O que sai do banco tem o mesmo hash do arquivo: leituras inválidas (NULL), flags e datas inclusos.
    assert {sid: dataset_digest(rows) for sid, rows in loaded.items()} == sessions
    from ml.preprocessing.windowing import load_raw_records_from_path
    assert dataset_digest([r for rows in loaded.values() for r in rows]) == dataset_digest(load_raw_records_from_path(tmp_path / "raw/demo"))
    assert any(r.distance_cm is None and not r.valid_ultrasonic for rows in loaded.values() for r in rows)
    summary = store.summary()["demo"]
    assert summary["sessions"] == 3 and summary["samples"] == sum(len(rows) for rows in loaded.values())
    # Mesmo identificador com outro conteúdo, ou em outra coorte, é conflito.
    changed = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    changed[0]["distance_cm"] = 12.345
    other = tmp_path / "outra.jsonl"
    other.write_text("".join(json.dumps(r) + "\n" for r in changed), encoding="utf-8")
    with pytest.raises(ValueError, match="Conflito"):
        store.record_file(other, "demo")
    with pytest.raises(ValueError, match="Conflito"):
        store.record_file(path, "synthetic")
    # Adulteração no banco é detectada na leitura, pelo hash registrado na chegada.
    with store.transaction() as db:
        db.execute("UPDATE labelled_samples SET label='HOLD' WHERE session_id='sessao_1' AND sample_idx=0 AND label<>'HOLD'")
        db.execute("UPDATE labelled_samples SET label='NEUTRAL' WHERE session_id='sessao_1' AND sample_idx=1 AND label='HOLD'")
        db.execute("UPDATE labelled_samples SET ts_ms=ts_ms+1 WHERE session_id='sessao_1' AND sample_idx=5")
    with pytest.raises(StoreError, match="sessao_1"):
        store.load("demo")
    store.close()


@needs_postgres
def test_consumer_writes_sessions_and_device_samples_to_postgres(database, tmp_path, monkeypatch, capsys):
    """Consumidor MQTT com banco: leitura do dispositivo e sessão rotulada só são confirmadas depois de gravadas."""
    import paho.mqtt.client as mqtt
    from types import SimpleNamespace

    from ml.mqtt_ingestion import TOPIC_PREFIX, consume

    rows = generate_synthetic_session("pessoa_mqtt", "sessao_mqtt", 321)
    session_payload = {"schema_version": 1, "cohort": "demo", "records": [r.to_dict() for r in rows]}
    # Uma sessão que já estava em arquivo antes de o banco existir.
    old = generate_synthetic_session("pessoa_antiga", "sessao_antiga", 322)
    persist_session({"schema_version": 1, "cohort": "demo", "records": [r.to_dict() for r in old]}, tmp_path / "raw")
    published = []

    class FakeClient:
        def __init__(self, *_args, **_kwargs):
            self.acks = []

        def reconnect_delay_set(self, **_kwargs): pass
        def max_inflight_messages_set(self, _n): pass
        def max_queued_messages_set(self, _n): pass
        def connect_async(self, *_args): pass
        def disconnect(self): pass

        def publish(self, topic, payload, qos):
            published.append((topic, json.loads(payload)))

        def ack(self, mid, _qos):
            self.acks.append(mid)

        def loop_forever(self, **_kwargs):
            for idx in range(12):
                self.on_message(self, None, SimpleNamespace(topic=TOPIC, payload=json.dumps(sample(idx)).encode(), qos=1, mid=idx, retain=False))
            for mid in (100, 101):         # a mesma sessão duas vezes: a segunda é duplicata
                self.on_message(self, None, SimpleNamespace(topic=TOPIC_PREFIX + "demo", payload=json.dumps(session_payload).encode(),
                                                            qos=1, mid=mid, retain=False))
            assert self.acks == [*range(12), 100, 101]

    monkeypatch.setattr(mqtt, "Client", FakeClient)
    monkeypatch.delenv("MOTIONLAB_MQTT_USERNAME", raising=False)
    monkeypatch.delenv("MOTIONLAB_MQTT_PASSWORD", raising=False)
    consume("localhost", 1883, tmp_path / "raw", allow_devices=True, database_url=database, device_receipts="summary")
    lines = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    ready = next(line for line in lines if line["status"] == "database_ready")
    from urllib.parse import urlsplit
    password = urlsplit(POSTGRES).password
    assert ready["sessions_imported_from_files"] == 1 and (not password or password not in ready["database"])
    assert [receipt["status"] for _, receipt in published] == ["persisted", "duplicate"]
    assert PostgresIotStore(database).stats()["samples"] == 12
    assert not (tmp_path / "iot").exists()                         # com banco, nenhum SQLite de telemetria é criado
    sessions = LabelledSessionStore(database)
    assert sessions.session_ids("demo") == {"sessao_mqtt", "sessao_antiga"}
    assert dataset_digest(sessions.load("demo")["sessao_mqtt"]) == published[0][1]["dataset_sha256"]
    assert (tmp_path / "raw/demo/sessao_mqtt.jsonl").is_file()     # o arquivo continua sendo a cópia de origem


@needs_postgres
def test_airflow_ingestion_reads_the_sessions_from_postgres(database, pipeline, monkeypatch):
    """Na stack a tarefa `ingest` do DAG lê as sessões do banco; o snapshot é o mesmo que sairia dos arquivos."""
    import shutil

    from ml.preprocessing.windowing import load_raw_records_from_path
    for index in range(2):
        rows = generate_synthetic_session(f"pessoa_{index}", f"sessao_{index}", 700 + index)
        persist_session({"schema_version": 1, "cohort": "demo", "records": [r.to_dict() for r in rows]}, pipeline.data / "raw")
    spec = pipeline.run["configuration"]()
    from_files = pipeline.run["ingest"](spec)
    files_snapshot = Path(from_files["raw_dir"])
    assert json.loads((files_snapshot / "ingestion.json").read_text(encoding="utf-8"))["session_source"] == "jsonl"
    expected = {p.name: p.read_bytes() for p in files_snapshot.glob("mqtt_sessions-*.jsonl")}
    assert sorted(expected) == ["mqtt_sessions-sessao_0.jsonl", "mqtt_sessions-sessao_1.jsonl"]

    assert LabelledSessionStore(database).backfill(pipeline.data / "raw") == 2
    shutil.rmtree(pipeline.data / "pipeline")       # o snapshot será regravado
    shutil.rmtree(pipeline.data / "raw")            # sem arquivos: as sessões só podem vir do banco
    monkeypatch.setenv("MOTIONLAB_DATABASE_URL", database)
    from_database = pipeline.run["ingest"](spec)
    snapshot = Path(from_database["raw_dir"])
    record = json.loads((snapshot / "ingestion.json").read_text(encoding="utf-8"))
    assert record["session_source"] == "postgresql"
    assert record["sources"]["mqtt_sessions"] == {"files": 2, "records": sum(len(b.splitlines()) for b in expected.values()),
                                                  "sessions": 2, "participants": 2}
    assert from_database["dataset_sha256"] == from_files["dataset_sha256"]
    assert {p.name: p.read_bytes() for p in snapshot.glob("mqtt_sessions-*.jsonl")} == expected
    assert dataset_digest(load_raw_records_from_path(snapshot)) == from_database["dataset_sha256"]
    # Com o banco configurado e sem sessões recebidas, a coorte real continua sem dados (o bootstrap é simulado).
    pipeline.conf.update(cohort="real")
    with pytest.raises(ValueError, match="Nenhum dado para ingerir"):
        pipeline.run["ingest"](pipeline.run["configuration"]())


def test_consumer_waits_for_a_database_that_comes_back_and_gives_up_after_the_deadline():
    from ml.mqtt_ingestion import retry_while_database_is_down
    attempts, pauses = [], []

    def flaky():
        attempts.append(len(attempts))
        if len(attempts) < 4:
            raise StoreError("banco reiniciando")
        return "gravado"

    # O banco volta na quarta tentativa: a gravação acontece, sem derrubar o consumidor.
    assert retry_while_database_is_down(flaky, patience_s=30, pause_s=0.25, sleep=pauses.append) == "gravado"
    assert len(attempts) == 4 and pauses == [0.25, 0.25, 0.25]
    # Banco que não volta: esgotado o prazo, o erro sobe (a mensagem fica sem ACK e o broker reenvia depois).
    with pytest.raises(StoreError):
        retry_while_database_is_down(lambda: (_ for _ in ()).throw(StoreError("fora do ar")), patience_s=0, sleep=pauses.append)
    # Erro que não é de indisponibilidade (dado inválido, disco do SQLite) não é repetido.
    calls = []
    with pytest.raises(ValueError):
        retry_while_database_is_down(lambda: calls.append(1) or (_ for _ in ()).throw(ValueError("conflito")), sleep=pauses.append)
    assert calls == [1] and len(pauses) == 3
