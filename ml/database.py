"""Banco de dados da aplicação no PostgreSQL: leituras dos dispositivos e sessões rotuladas.

Na stack Docker o consumidor MQTT grava aqui o que recebe, a API lê daqui a telemetria e o
Airflow lê daqui as sessões que entram no treino. Fora do Docker (uso local e testes) o projeto
continua com SQLite e JSONL: este módulo só é usado quando existe uma URL `postgresql://`, e o
driver só é importado nesse momento.

Tabelas (banco `motionlab`):
- `samples`: uma linha por leitura recebida em `motionlab/v1/devices/<id>/samples`, sem rótulo;
- `labelled_sessions` e `labelled_samples`: sessões rotuladas recebidas em
  `motionlab/v1/sessions/<coorte>`, com o hash que identifica cada sessão.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, TimeoutError as DeadlineExceeded
from contextlib import contextmanager
import datetime as dt
import hashlib
import json
import math
from pathlib import Path
import time
from urllib.parse import urlsplit

DATABASE_ENV = "MOTIONLAB_DATABASE_URL"
COHORTS = ("real", "synthetic", "demo")

SCHEMA = """
CREATE TABLE IF NOT EXISTS samples (
    id BIGSERIAL PRIMARY KEY,
    device_id TEXT NOT NULL,
    session_id TEXT NOT NULL,
    sample_idx BIGINT NOT NULL,
    ts_ms BIGINT NOT NULL,
    distance_cm DOUBLE PRECISION,
    valid_ultrasonic BOOLEAN NOT NULL,
    ir_detected BOOLEAN NOT NULL,
    valid_ir BOOLEAN NOT NULL,
    data_origin TEXT NOT NULL,
    dropped_total BIGINT NOT NULL,
    payload TEXT NOT NULL,
    received_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    UNIQUE (device_id, session_id, sample_idx)
);
CREATE INDEX IF NOT EXISTS samples_received_at ON samples (received_at);
CREATE TABLE IF NOT EXISTS labelled_sessions (
    session_id TEXT PRIMARY KEY,
    cohort TEXT NOT NULL,
    participant_id TEXT NOT NULL,
    data_origin TEXT NOT NULL,
    dataset_sha256 TEXT NOT NULL,
    samples INTEGER NOT NULL,
    received_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);
CREATE TABLE IF NOT EXISTS labelled_samples (
    session_id TEXT NOT NULL REFERENCES labelled_sessions (session_id) ON DELETE CASCADE,
    sample_idx INTEGER NOT NULL,
    participant_id TEXT NOT NULL,
    ts_ms BIGINT NOT NULL,
    label TEXT NOT NULL,
    distance_cm DOUBLE PRECISION,
    valid_ultrasonic BOOLEAN NOT NULL,
    ir_detected BOOLEAN NOT NULL,
    pot_norm DOUBLE PRECISION NOT NULL,
    data_origin TEXT NOT NULL,
    captured_at_iso TEXT NOT NULL,
    capture_segment INTEGER,
    PRIMARY KEY (session_id, sample_idx)
);
ALTER TABLE labelled_samples ADD COLUMN IF NOT EXISTS capture_segment INTEGER;
"""
_SCHEMA_LOCK = 7_163_001  # trava de aviso: dois serviços subindo juntos não criam as tabelas ao mesmo tempo
_READY = set()             # URLs em que este processo já conferiu as tabelas
_DOWN_UNTIL = {}           # URL -> instante (relógio monotônico) antes do qual não se tenta conectar de novo
_CONNECTOR = ThreadPoolExecutor(max_workers=4, thread_name_prefix="motionlab-db")


class StoreError(OSError):
    """Banco indisponível ou operação recusada por ele. Quem grava não confirma a mensagem ao broker."""


def is_database_url(target):
    return isinstance(target, str) and target.startswith(("postgresql://", "postgres://"))


def redact(url):
    """Endereço do banco sem a senha, para logs e mensagens de erro."""
    parsed = urlsplit(url)
    host = parsed.hostname or "?"
    return f"{parsed.scheme}://{parsed.username or '?'}@{host}:{parsed.port or 5432}{parsed.path}"


def _close_late(future):
    """Fecha a conexão que só ficou pronta depois de quem a pediu ter desistido."""
    try:
        future.result().close()
    except Exception:
        pass


class Database:
    """Conexão com o PostgreSQL.

    `persistent=True` mantém uma conexão aberta: é o modo do consumidor MQTT, que grava sem parar e
    encerra o processo se o banco cair (o broker reenvia o que ficou sem confirmação). Quem só lê
    (API, monitoramento) abre uma conexão por consulta, com prazo curto; depois de uma falha, as
    consultas seguintes respondem "indisponível" na hora por alguns segundos, em vez de cada uma
    esperar de novo por um banco fora do ar.
    """

    def __init__(self, url, *, persistent=False, connect_timeout=None, retry_after=None):
        if not is_database_url(url):
            raise ValueError("Banco de dados: informe uma URL postgresql://usuario:senha@host:porta/banco.")
        self.url, self.persistent = url, persistent
        self.connect_timeout = connect_timeout if connect_timeout is not None else (5.0 if persistent else 1.5)
        self.retry_after = retry_after if retry_after is not None else (0.0 if persistent else 10.0)
        self.name = redact(url)
        self._connection = None

    def _open(self):
        import psycopg2
        if self._connection is not None and not self._connection.closed:
            return self._connection
        if time.monotonic() < _DOWN_UNTIL.get(self.url, 0.0):
            raise StoreError(f"Banco de dados indisponível ({self.name}): aguardando para tentar de novo")
        # O prazo cobre também a resolução do nome do serviço, que o timeout do driver não cobre.
        attempt = _CONNECTOR.submit(psycopg2.connect, self.url, connect_timeout=max(2, math.ceil(self.connect_timeout)),
                                    application_name="motionlab")
        try:
            self._connection = attempt.result(timeout=self.connect_timeout)
        except DeadlineExceeded:
            attempt.add_done_callback(_close_late)
            _DOWN_UNTIL[self.url] = time.monotonic() + self.retry_after
            raise StoreError(f"Banco de dados indisponível ({self.name}): sem resposta no prazo") from None
        except psycopg2.Error:
            _DOWN_UNTIL[self.url] = time.monotonic() + self.retry_after
            raise
        _DOWN_UNTIL.pop(self.url, None)
        return self._connection

    def close(self):
        if self._connection is not None and not self._connection.closed:
            self._connection.close()
        self._connection = None

    @contextmanager
    def transaction(self):
        """Um cursor dentro de uma transação: COMMIT ao sair, ROLLBACK se houver exceção."""
        import psycopg2
        try:
            connection = self._open()
            try:
                if self.url not in _READY:
                    # Tabelas criadas em transação própria: um ROLLBACK de quem chamou não as desfaz.
                    with connection:
                        with connection.cursor() as cursor:
                            cursor.execute("SELECT pg_advisory_xact_lock(%s)", (_SCHEMA_LOCK,))
                            cursor.execute(SCHEMA)
                    _READY.add(self.url)
                with connection:
                    with connection.cursor() as cursor:
                        yield cursor
            finally:
                if not self.persistent:
                    self.close()
        except psycopg2.Error as exc:
            self.close()
            _READY.discard(self.url)      # o banco pode ter sido recriado: confere as tabelas na próxima vez
            raise StoreError(f"Banco de dados indisponível ({self.name}): {type(exc).__name__}") from exc


class PostgresIotStore(Database):
    """Telemetria por amostra no PostgreSQL, com as mesmas garantias do `IotStore` em SQLite.

    A leitura só é confirmada ao broker depois do COMMIT. A chave (dispositivo, sessão, índice)
    torna o reenvio idempotente; conteúdo diferente para a mesma chave é conflito. Uma trava por
    sessão serializa a conferência de ordem entre processos concorrentes.
    """

    def persist(self, topic, payload, *, allow_physical=False):
        from ml.iot_ingestion import validate_sample
        sample = validate_sample(topic, payload, allow_physical=allow_physical)
        canonical = json.dumps(sample, sort_keys=True, separators=(",", ":"), allow_nan=False)
        device, session, idx = key = sample["device_id"], sample["session_id"], sample["sample_idx"]
        with self.transaction() as db:
            db.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (f"{device}/{session}",))
            db.execute("SELECT payload FROM samples WHERE device_id=%s AND session_id=%s AND sample_idx=%s", key)
            existing = db.fetchone()
            if existing:
                if existing[0] != canonical:
                    raise ValueError("Conflito IoT: mesma chave com conteúdo diferente.")
                status = "duplicate"
            else:
                db.execute("SELECT data_origin FROM samples WHERE device_id=%s AND session_id=%s LIMIT 1", (device, session))
                identity = db.fetchone()
                if identity and identity[0] != sample["data_origin"]:
                    raise ValueError("Origem alterada dentro da sessão IoT.")
                for op, order in (("<", "DESC"), (">", "ASC")):
                    db.execute("SELECT ts_ms, dropped_total FROM samples WHERE device_id=%s AND session_id=%s "
                               f"AND sample_idx {op} %s ORDER BY sample_idx {order} LIMIT 1", key)
                    neighbor = db.fetchone()
                    if neighbor and ((op == "<" and (neighbor[0] >= sample["ts_ms"] or neighbor[1] > sample["dropped_total"])) or
                                     (op == ">" and (neighbor[0] <= sample["ts_ms"] or neighbor[1] < sample["dropped_total"]))):
                        raise ValueError("Ordem temporal/contador inconsistente com a sequência IoT.")
                db.execute(
                    "INSERT INTO samples (device_id, session_id, sample_idx, ts_ms, distance_cm, valid_ultrasonic, "
                    "ir_detected, valid_ir, data_origin, dropped_total, payload) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                    (*key, sample["ts_ms"], sample["distance_cm"] if sample["valid_ultrasonic"] else None,
                     sample["valid_ultrasonic"], sample["ir_detected"], sample["valid_ir"], sample["data_origin"],
                     sample["dropped_total"], canonical))
                status = "persisted"
        return {"status": status, "device_id": device, "session_id": session, "sample_idx": idx,
                "sample_sha256": hashlib.sha256(canonical.encode()).hexdigest(),
                "physical_validation": "pending", "scope": "unlabelled_telemetry"}

    def stats(self, *, window_s=10):
        """Totais e ritmo de chegada da telemetria, para o monitoramento em tempo de execução."""
        since = dt.datetime.now(dt.timezone.utc) - dt.timedelta(seconds=window_s)
        with self.transaction() as db:
            db.execute("SELECT COUNT(*), COUNT(DISTINCT device_id), MAX(received_at) FROM samples")
            total, devices, last = db.fetchone()
            db.execute("SELECT COUNT(*), COALESCE(SUM(lost), 0) FROM (SELECT MAX(dropped_total) AS lost FROM samples "
                       "GROUP BY device_id, session_id) AS per_session")
            sessions, dropped = db.fetchone()
            db.execute("SELECT COUNT(*) FROM samples WHERE received_at >= %s", (since,))
            recent = db.fetchone()[0]
        return {"samples": int(total), "devices": int(devices), "sessions": int(sessions),
                "last_received_at_iso": last.astimezone(dt.timezone.utc).isoformat() if last else None,
                "samples_per_second": round(recent / window_s, 2), "dropped_total": int(dropped)}

    def prune(self, max_rows):
        """Mantém só as `max_rows` leituras recebidas por último; devolve quantas foram apagadas."""
        if max_rows < 1:
            raise ValueError("Limite de telemetria deve ser positivo.")
        with self.transaction() as db:
            db.execute("DELETE FROM samples WHERE id <= (SELECT id FROM samples ORDER BY id DESC LIMIT 1 OFFSET %s)", (max_rows,))
            return db.rowcount

    def latest_windows(self, *, limit=512, max_sessions=64):
        if not 2 <= limit <= 512 or not 1 <= max_sessions <= 64:
            raise ValueError("Leitura IoT limitada a 512 amostras e 64 sessões.")
        with self.transaction() as db:
            # Sessões mais recentes por recepção (não compara relógios de boots distintos).
            db.execute("SELECT device_id, session_id, MAX(id) AS last FROM samples GROUP BY device_id, session_id "
                       "ORDER BY last DESC LIMIT %s", (max_sessions,))
            windows = []
            for device, session, _ in db.fetchall():
                db.execute("SELECT payload FROM samples WHERE device_id=%s AND session_id=%s ORDER BY sample_idx DESC LIMIT %s",
                           (device, session, limit))
                tail = []
                for (payload,) in db.fetchall():
                    sample = json.loads(payload)
                    if tail and sample["sample_idx"] != tail[-1]["sample_idx"] - 1:
                        break  # Nunca interpolar perda de transporte ou misturar janelas através de lacuna.
                    tail.append(sample)
                windows.append(list(reversed(tail)))
        yield from windows


class LabelledSessionStore(Database):
    """Sessões rotuladas no PostgreSQL: o que o consumidor MQTT recebeu e o Airflow usa no treino."""

    def record(self, rows, cohort):
        """Grava uma sessão inteira de uma vez. Reenvio idêntico é duplicata; conteúdo diferente é conflito."""
        from ml.experiment import dataset_digest
        from psycopg2.extras import execute_values
        if cohort not in COHORTS or not rows or len({r.session_id for r in rows}) != 1:
            raise ValueError("Sessão rotulada exige uma coorte válida e um único session_id.")
        digest, first = dataset_digest(rows), rows[0]
        with self.transaction() as db:
            db.execute("INSERT INTO labelled_sessions (session_id, cohort, participant_id, data_origin, dataset_sha256, samples) "
                       "VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT (session_id) DO NOTHING RETURNING session_id",
                       (first.session_id, cohort, first.participant_id, first.data_origin, digest, len(rows)))
            if db.fetchone() is None:
                db.execute("SELECT dataset_sha256, cohort FROM labelled_sessions WHERE session_id=%s", (first.session_id,))
                if db.fetchone() != (digest, cohort):
                    raise ValueError("Conflito: session_id já existe no banco com conteúdo ou coorte diferente.")
                return {"status": "duplicate", "session_id": first.session_id, "dataset_sha256": digest}
            execute_values(db, "INSERT INTO labelled_samples (session_id, sample_idx, participant_id, ts_ms, label, "
                               "distance_cm, valid_ultrasonic, ir_detected, pot_norm, data_origin, captured_at_iso, capture_segment) VALUES %s",
                           [(r.session_id, r.sample_idx, r.participant_id, r.ts_ms, r.label, r.distance_cm,
                             r.valid_ultrasonic, r.ir_detected, r.pot_norm, r.data_origin, r.captured_at_iso, r.capture_segment)
                            for r in rows])
        return {"status": "persisted", "session_id": first.session_id, "dataset_sha256": digest}

    def record_file(self, path, cohort):
        """Grava no banco uma sessão já persistida em JSONL (o arquivo é a cópia de origem)."""
        from ml.schemas import RawSampleRecord
        lines = Path(path).read_text(encoding="utf-8").splitlines()
        return self.record([RawSampleRecord.from_dict(json.loads(line)) for line in lines if line], cohort)

    def backfill(self, raw_root):
        """Importa as sessões em JSONL que ainda não estão no banco; devolve quantas entraram.

        O banco pode ter sido recriado (por exemplo, com `docker compose down -v`) enquanto os
        arquivos continuam na pasta de dados. Rodar de novo não duplica nada.
        """
        known, added = self.session_ids(), 0
        for cohort in COHORTS:
            for path in sorted((Path(raw_root) / cohort).glob("*.jsonl")):
                if path.stem not in known and self.record_file(path, cohort)["status"] == "persisted":
                    added += 1
        return added

    def session_ids(self, cohort=None):
        with self.transaction() as db:
            if cohort is None:
                db.execute("SELECT session_id FROM labelled_sessions")
            else:
                db.execute("SELECT session_id FROM labelled_sessions WHERE cohort=%s", (cohort,))
            return {row[0] for row in db.fetchall()}

    def load(self, cohort):
        """Sessões de uma coorte, como `{session_id: [RawSampleRecord, ...]}`, conferidas pelo hash."""
        from ml.experiment import dataset_digest
        from ml.schemas import RawSampleRecord
        with self.transaction() as db:
            db.execute("SELECT session_id, dataset_sha256 FROM labelled_sessions WHERE cohort=%s ORDER BY session_id", (cohort,))
            expected = dict(db.fetchall())
            db.execute("SELECT s.participant_id, s.session_id, s.sample_idx, s.ts_ms, s.label, s.distance_cm, s.valid_ultrasonic, "
                       "s.ir_detected, s.pot_norm, s.data_origin, s.captured_at_iso, s.capture_segment FROM labelled_samples s "
                       "JOIN labelled_sessions l USING (session_id) WHERE l.cohort=%s ORDER BY s.session_id, s.sample_idx", (cohort,))
            sessions = {session_id: [] for session_id in expected}
            for row in db.fetchall():
                sessions[row[1]].append(RawSampleRecord(*row))
        for session_id, rows in sessions.items():
            # O que sai do banco precisa ser exatamente o que foi recebido.
            if dataset_digest(rows) != expected[session_id]:
                raise StoreError(f"Sessão {session_id} no banco não confere com o hash registrado.")
        return sessions

    def summary(self):
        with self.transaction() as db:
            db.execute("SELECT cohort, COUNT(*), COALESCE(SUM(samples), 0), MAX(received_at) FROM labelled_sessions GROUP BY cohort")
            rows = db.fetchall()
        return {cohort: {"sessions": int(sessions), "samples": int(samples),
                         "last_received_at_iso": last.astimezone(dt.timezone.utc).isoformat() if last else None}
                for cohort, sessions, samples, last in rows}
