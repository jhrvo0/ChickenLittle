"""Novas sessões persistidas → inferência automática, preservando origem e hash."""
from __future__ import annotations

import datetime as dt
import json
import sqlite3
from pathlib import Path
from threading import Event, Thread
from uuid import uuid4

import numpy as np

from ml.experiment import dataset_digest, validate_corpus
from ml.preprocessing.windowing import load_raw_records_from_path, preprocess_records
from ml.schemas import FEATURE_NAMES

PROCESSING_VERSION = 4  # 4: a linha do tempo marca quais janelas entram no acerto (rótulo dominante)


def session_timeline(bundle, rows, windows):
    """Classifica todas as janelas de uma sessão rotulada e compara com o rótulo de cada janela.

    `windows` inclui as janelas de transição, para a linha do tempo ficar contínua. A acurácia e o
    F1-macro usam só as janelas que o treino também usaria (rótulo dominante em 60% ou mais).
    """
    from sklearn.metrics import f1_score

    names = list(bundle.class_names)
    probabilities = bundle.estimator.predict_proba(np.asarray([w.features for w in windows], dtype=float))
    classes = [int(c) for c in bundle.estimator.classes_]
    predicted = [classes[int(i)] for i in np.argmax(probabilities, axis=1)]
    expected = [names.index(w.label) if w.label in names else -1 for w in windows]
    evaluated = {(w.start_ts_ms, w.end_ts_ms) for w in preprocess_records(rows, bundle.preprocessing_config)}
    pairs = [(e, p) for w, e, p in zip(windows, expected, predicted) if e >= 0 and (w.start_ts_ms, w.end_ts_ms) in evaluated]
    summary = {"class_names": names,
               "timeline": {"t_ms": [w.end_ts_ms for w in windows], "predicted": predicted, "expected": expected,
                            # Janelas de transição entre gestos têm rótulo ambíguo: aparecem, mas não contam.
                            "evaluated": [(w.start_ts_ms, w.end_ts_ms) in evaluated for w in windows],
                            "confidence": [round(float(row.max()), 4) for row in probabilities]},
               "predicted_counts": {names[c]: predicted.count(c) for c in sorted(set(predicted))},
               "evaluated_windows": len(pairs), "window_accuracy": None, "window_f1_macro": None}
    if pairs:
        truth, guess = zip(*pairs)
        summary["window_accuracy"] = round(sum(t == g for t, g in pairs) / len(pairs), 4)
        summary["window_f1_macro"] = round(float(f1_score(truth, guess, labels=list(range(len(names))),
                                                          average="macro", zero_division=0)), 4)
    return summary


class PredictionWorker:
    def __init__(self, service, raw_root, output, interval=2, *, iot_db=None):
        self.service, self.raw_root, self.output = service, Path(raw_root) if raw_root else None, Path(output)
        self.iot_db = iot_db or None      # arquivo SQLite ou URL postgresql:// da telemetria
        self.interval, self.stop = interval, Event()
        self.thread = Thread(target=self._run, name="motionlab-inference", daemon=True)

    def start(self):
        self.thread.start()

    def close(self):
        self.stop.set()
        self.thread.join(timeout=10)

    def tick(self):
        with self.service.lock:
            status = self.service.status()
            if status["status"] != "ready":
                return
            previous = self.service.predictions()
            cached = {(p["input_origin"], p["session_id"], p["dataset_sha256"]): p for p in previous["items"]
                      if p.get("processing_version") == PROCESSING_VERSION}
            items, errors = [], []
            for cohort in ("real", "synthetic", "demo"):
                for path in sorted((self.raw_root / cohort).glob("*.jsonl")) if self.raw_root else ():
                    try:
                        rows = load_raw_records_from_path(path)
                        validate_corpus(rows, cohort)
                        if len({r.session_id for r in rows}) != 1:
                            raise ValueError("Arquivo exige uma única sessão.")
                        digest = dataset_digest(rows)
                        key = (cohort, rows[0].session_id, digest)
                        if key in cached:
                            items.append(cached[key])
                            continue
                        windows = preprocess_records(rows, self.service.bundle.preprocessing_config, keep_ambiguous_transitions=True)
                        if not windows:
                            raise ValueError("Sessão sem janela válida.")
                        # Campos de topo: a última janela, como antes. O resumo traz todas as janelas.
                        prediction = self.service.infer({"schema_version": 1, "input_origin": cohort,
                                                         "features": list(windows[-1].features),
                                                         "feature_names": list(FEATURE_NAMES)})
                        # Acurácia em sessão que entrou no treino ou na validação do modelo é otimista;
                        # o painel separa essas sessões das realmente novas.
                        seen = rows[0].session_id in set(getattr(self.service.bundle, "development_sessions", ()) or ())
                        items.append({**prediction, "session_id": rows[0].session_id, "dataset_sha256": digest,
                                      "participant_id": rows[0].participant_id, "seen_in_training": seen,
                                      "processing_version": PROCESSING_VERSION, "window_end_ts_ms": windows[-1].end_ts_ms,
                                      "samples": len(rows), "windows": len(windows), "scope": "last_window_of_session",
                                      **session_timeline(self.service.bundle, rows, windows),
                                      "generated_at_iso": dt.datetime.now(dt.timezone.utc).isoformat()})
                    except (OSError, ValueError, TypeError, KeyError) as exc:
                        errors.append({"cohort": cohort, "file": path.name, "error": type(exc).__name__})
            if self.iot_db:
                from ml.database import is_database_url
                from ml.iot_ingestion import open_iot_reader, predict_iot_windows
                try:
                    store = open_iot_reader(self.iot_db)
                    if store is not None:
                        items.extend(predict_iot_windows(store, self.service))
                except (sqlite3.Error, OSError, ValueError, TypeError, KeyError) as exc:
                    # Banco de telemetria fora do ar não interrompe as previsões das sessões rotuladas.
                    source = "postgresql" if is_database_url(self.iot_db) else Path(self.iot_db).name
                    errors.append({"cohort": "iot", "file": source, "error": type(exc).__name__})
            result = {"schema_version": 1, "status": "ready" if items else "pending", "items": items,
                      "errors": errors, "physical_validation": "pending"}
            self.output.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.output.with_name(f".{self.output.name}-{uuid4().hex}.tmp")
            try:
                temporary.write_text(json.dumps(result, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8")
                temporary.replace(self.output)
            finally:
                temporary.unlink(missing_ok=True)

    def _run(self):
        while not self.stop.is_set():
            try:
                self.tick()
            except Exception as exc:
                print(json.dumps({"status": "prediction_worker_error", "error": type(exc).__name__}), flush=True)
            self.stop.wait(self.interval)
