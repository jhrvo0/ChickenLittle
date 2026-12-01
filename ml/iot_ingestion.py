"""Telemetria IoT v1: amostras sem rótulos, fora dos corpora de treino/avaliação."""
from __future__ import annotations

import datetime as dt
from contextlib import contextmanager
import hashlib
import json
import math
from pathlib import Path
import re
import sqlite3

DEVICE_TOPIC = "motionlab/v1/devices/"
MAX_PACKET_BYTES = 1024
MAX_INTEGER = 2**63 - 1  # SQLite INTEGER; séculos de operação à taxa de aquisição atual.
ORIGINS = {"real_hardware": "real", "synthetic_simulator": "synthetic"}
_ID = re.compile(r"[A-Za-z0-9_-]{1,96}\Z")


def validate_sample(topic, payload, *, allow_physical=False):
    """Não infere proveniência, relógio civil, participante nem verdade de gesto."""
    required = {"schema_version", "kind", "device_id", "session_id", "sample_idx", "ts_ms",
                "data_origin", "distance_cm", "valid_ultrasonic", "ir_detected", "valid_ir",
                "captured_at_iso", "clock_source", "physical_validation", "dropped_total"}
    if not isinstance(payload, dict) or not required <= payload.keys():
        raise ValueError("Amostra IoT incompleta.")
    if type(payload["schema_version"]) is not int or payload["schema_version"] != 1 or payload["kind"] != "sample":
        raise ValueError("Amostra IoT exige schema_version=1, kind=sample.")
    for key in ("device_id", "session_id"):
        if not isinstance(payload[key], str) or not _ID.fullmatch(payload[key]):
            raise ValueError("Identificação IoT inválida.")
    if topic != DEVICE_TOPIC + payload["device_id"] + "/samples":
        raise ValueError("Dispositivo e tópico divergentes.")
    origin = payload["data_origin"]
    if not isinstance(origin, str) or origin not in ORIGINS:
        raise ValueError("Origem IoT inválida.")
    if origin == "real_hardware" and not allow_physical:
        raise ValueError("Ingestão de origem física exige --allow-real.")
    if payload["physical_validation"] != "pending":
        raise ValueError("Payload não pode atestar validação física.")
    if payload["clock_source"] != "monotonic_boot" or payload["captured_at_iso"] is not None:
        raise ValueError("Relógio IoT v1 exige monotonic_boot e captured_at_iso=null.")
    for key in ("sample_idx", "ts_ms", "dropped_total"):
        if type(payload[key]) is not int or not 0 <= payload[key] <= MAX_INTEGER:
            raise ValueError("Sequência, timestamp e perdas devem ser inteiros não negativos de 63 bits.")
    for key in ("valid_ultrasonic", "ir_detected", "valid_ir"):
        if type(payload[key]) is not bool:
            raise ValueError("Flags IoT devem ser booleanos JSON.")
    distance = payload["distance_cm"]
    # Limitar antes de isfinite evita OverflowError na conversão de inteiros JSON enormes.
    if (isinstance(distance, bool) or not isinstance(distance, (int, float)) or
            not -1 <= distance <= 400 or not math.isfinite(distance)):
        raise ValueError("Distância IoT deve ser finita.")
    if payload["valid_ultrasonic"]:
        if not 2 <= distance <= 400:
            raise ValueError("Distância válida fora de 2..400 cm.")
    elif distance != -1:
        raise ValueError("Leitura inválida exige distance_cm=-1, como no USB v1.")
    # Apenas campos contratados; extensões desconhecidas não viram dados acadêmicos.
    normalized = {key: payload[key] for key in sorted(required)}
    normalized["distance_cm"] = float(distance)
    return normalized


class IotStore:
    """COMMIT síncrono antes do PUBACK; chave única sobrevive a reinícios do consumidor.

    WAL permite snapshots de inferência concorrentes. Nunca produz RawSampleRecord nem
    grava nos diretórios real/demo/synthetic. Limites de janela restringem RAM do leitor.
    """

    def __init__(self, path):
        self.path = Path(path)
        self.name = self.path.name
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("""CREATE TABLE IF NOT EXISTS samples (
                device_id TEXT NOT NULL, session_id TEXT NOT NULL, sample_idx INTEGER NOT NULL,
                ts_ms INTEGER NOT NULL, data_origin TEXT NOT NULL, dropped_total INTEGER NOT NULL,
                payload TEXT NOT NULL, received_at_iso TEXT NOT NULL,
                PRIMARY KEY(device_id, session_id, sample_idx))""")
            # O monitoramento conta as leituras recentes pela hora de recepção.
            db.execute("CREATE INDEX IF NOT EXISTS samples_received_at ON samples(received_at_iso)")

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=10)
        try:
            db.execute("PRAGMA synchronous=FULL")
            with db:
                yield db
        finally:
            db.close()

    def persist(self, topic, payload, *, allow_physical=False):
        sample = validate_sample(topic, payload, allow_physical=allow_physical)
        canonical = json.dumps(sample, sort_keys=True, separators=(",", ":"), allow_nan=False)
        key = sample["device_id"], sample["session_id"], sample["sample_idx"]
        with self.connect() as db:
            # Serializa verificação de conflito e INSERT, inclusive entre processos.
            db.execute("BEGIN IMMEDIATE")
            existing = db.execute("SELECT payload FROM samples WHERE device_id=? AND session_id=? AND sample_idx=?", key).fetchone()
            if existing:
                if existing[0] != canonical:
                    raise ValueError("Conflito IoT: mesma chave com conteúdo diferente.")
                status = "duplicate"
            else:
                device, session, idx = key
                identity = db.execute("SELECT data_origin FROM samples WHERE device_id=? AND session_id=? LIMIT 1", (device, session)).fetchone()
                if identity and identity[0] != sample["data_origin"]:
                    raise ValueError("Origem alterada dentro da sessão IoT.")
                for op, order in (("<", "DESC"), (">", "ASC")):
                    neighbor = db.execute(f"SELECT ts_ms,dropped_total FROM samples WHERE device_id=? AND session_id=? AND sample_idx {op} ? ORDER BY sample_idx {order} LIMIT 1", key).fetchone()
                    if neighbor and ((op == "<" and (neighbor[0] >= sample["ts_ms"] or neighbor[1] > sample["dropped_total"])) or
                                     (op == ">" and (neighbor[0] <= sample["ts_ms"] or neighbor[1] < sample["dropped_total"]))):
                        raise ValueError("Ordem temporal/contador inconsistente com a sequência IoT.")
                received = dt.datetime.now(dt.timezone.utc).isoformat()
                db.execute("INSERT INTO samples VALUES (?,?,?,?,?,?,?,?)", (*key, sample["ts_ms"], sample["data_origin"], sample["dropped_total"], canonical, received))
                status = "persisted"
        return {"status": status, "device_id": key[0], "session_id": key[1], "sample_idx": key[2],
                "sample_sha256": hashlib.sha256(canonical.encode()).hexdigest(),
                "physical_validation": "pending", "scope": "unlabelled_telemetry"}

    def stats(self, *, window_s=10):
        """Totais e ritmo de chegada da telemetria, para o monitoramento em tempo de execução."""
        since = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(seconds=window_s)).isoformat()
        with self.connect() as db:
            total, devices, last = db.execute(
                "SELECT COUNT(*), COUNT(DISTINCT device_id), MAX(received_at_iso) FROM samples").fetchone()
            sessions = db.execute("SELECT COUNT(*) FROM (SELECT 1 FROM samples GROUP BY device_id, session_id)").fetchone()[0]
            recent = db.execute("SELECT COUNT(*) FROM samples WHERE received_at_iso >= ?", (since,)).fetchone()[0]
            dropped = db.execute("SELECT COALESCE(SUM(lost), 0) FROM (SELECT MAX(dropped_total) AS lost FROM samples "
                                 "GROUP BY device_id, session_id)").fetchone()[0]
        return {"samples": int(total), "devices": int(devices), "sessions": int(sessions),
                "last_received_at_iso": last, "samples_per_second": round(recent / window_s, 2),
                "dropped_total": int(dropped)}

    def prune(self, max_rows):
        """Mantém só as `max_rows` leituras recebidas por último; devolve quantas foram apagadas.

        A telemetria por amostra não é corpus de treino: é o registro recente do que o dispositivo
        enviou. Sem limite, um dispositivo a 70 ms grava mais de um milhão de linhas por dia.
        """
        if max_rows < 1:
            raise ValueError("Limite de telemetria deve ser positivo.")
        with self.connect() as db:
            # A ordem de inserção (rowid) é a ordem de chegada: o corte não depende do relógio.
            return db.execute("DELETE FROM samples WHERE rowid <= (SELECT rowid FROM samples ORDER BY rowid DESC "
                              "LIMIT 1 OFFSET ?)", (max_rows,)).rowcount

    def latest_windows(self, *, limit=512, max_sessions=64):
        if not 2 <= limit <= 512 or not 1 <= max_sessions <= 64:
            raise ValueError("Leitura IoT limitada a 512 amostras e 64 sessões.")
        with self.connect() as db:
            # Sessões mais recentes por recepção (não compara relógios de boots distintos).
            sessions = db.execute("SELECT device_id,session_id,MAX(received_at_iso) AS last FROM samples GROUP BY device_id,session_id ORDER BY last DESC LIMIT ?", (max_sessions,)).fetchall()
            for device, session, _ in sessions:
                rows = db.execute("SELECT payload FROM samples WHERE device_id=? AND session_id=? ORDER BY sample_idx DESC LIMIT ?", (device, session, limit)).fetchall()
                tail = []
                for row in rows:
                    sample = json.loads(row[0])
                    if tail and sample["sample_idx"] != tail[-1]["sample_idx"] - 1:
                        break  # Nunca interpolar perda de transporte ou misturar janelas através de lacuna.
                    tail.append(sample)
                yield list(reversed(tail))


def open_iot_store(target, *, persistent=False):
    """Abre o armazenamento de telemetria: URL `postgresql://` (stack Docker) ou arquivo SQLite."""
    from ml.database import PostgresIotStore, is_database_url
    if is_database_url(target):
        return PostgresIotStore(target, persistent=persistent)
    return IotStore(target)


def open_iot_reader(target):
    """Para quem só lê. Sem destino configurado, ou com o arquivo SQLite ainda inexistente, devolve None."""
    from ml.database import is_database_url
    if target is None:
        return None
    if is_database_url(target):
        return open_iot_store(target)
    return IotStore(target) if Path(target).is_file() else None


def predict_iot_windows(store, service):
    """Reusa filtro/features e inferência da API; nenhum rótulo é criado ou usado."""
    import numpy as np

    from ml.preprocessing.features import extract_window_features
    from ml.preprocessing.filtering import CausalSignalFilter
    from ml.schemas import FEATURE_NAMES
    cfg = service.bundle.preprocessing_config
    results, devices = [], set()
    for rows in store.latest_windows():          # sessões da mais recente para a mais antiga
        width = cfg.window_size
        sample = rows[-1]
        if sample["device_id"] in devices:
            continue  # Boot anterior do mesmo dispositivo: só o mais recente descreve o estado atual.
        devices.add(sample["device_id"])
        if len(rows) < width or not all(row["valid_ir"] for row in rows[-width:]):
            continue
        signal_filter = CausalSignalFilter(cfg)
        filtered = [signal_filter.step(row["distance_cm"], row["valid_ultrasonic"]) for row in rows]

        def window_features(end):
            return extract_window_features(
                [d for d, _ in filtered[end - width:end]], [row["ts_ms"] for row in rows[end - width:end]],
                [row["ir_detected"] for row in rows[end - width:end]], [invalid for _, invalid in filtered[end - width:end]],
                inversion_deadband_cm=cfg.inversion_deadband_cm)

        features = window_features(len(rows))
        prediction = service.infer({"schema_version": 1, "input_origin": ORIGINS[sample["data_origin"]],
                                    "features": list(features), "feature_names": list(FEATURE_NAMES)})
        # Linha do tempo: todas as janelas das leituras recentes, ancoradas na leitura mais nova e
        # espaçadas como no treino. Janelas com IR inválido ficam de fora.
        ends = [end for end in reversed(range(len(rows), width - 1, -max(1, cfg.stride)))
                if all(row["valid_ir"] for row in rows[end - width:end])]
        probabilities = service.bundle.estimator.predict_proba(np.asarray([window_features(end) for end in ends], dtype=float))
        classes = [int(c) for c in service.bundle.estimator.classes_]
        timeline = {"t_ms": [rows[end - 1]["ts_ms"] for end in ends],
                    "predicted": [classes[int(i)] for i in np.argmax(probabilities, axis=1)],
                    "confidence": [round(float(row.max()), 4) for row in probabilities]}
        digest = hashlib.sha256(json.dumps(rows, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        results.append({**prediction, "device_id": sample["device_id"], "session_id": sample["session_id"],
                        "dataset_sha256": digest, "samples": len(rows), "windows": 1,
                        "window_end_ts_ms": sample["ts_ms"], "processing_version": 2,
                        "scope": "live_iot_unlabelled", "data_origin": sample["data_origin"],
                        "class_names": list(service.bundle.class_names), "timeline": timeline,
                        "physical_validation": "pending", "generated_at_iso": dt.datetime.now(dt.timezone.utc).isoformat()})
    return results
