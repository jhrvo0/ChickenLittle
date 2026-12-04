"""Inferências do modelo treinado com dados reais em cada sessão real, para o painel (aba Inferências).

O experimento real roda fora da stack: as sessões gravadas com a placa não passam pela API, que só
classifica o que chega por MQTT com o modelo publicado. Este módulo classifica as sessões de
`data/real/` com o modelo escolhido no experimento real e grava, no mesmo formato das previsões da
API, `reports/experimento_real/predictions.json`, que a API serve junto com as suas.

Cada sessão diz se a pessoa entrou no desenvolvimento do modelo (`seen_in_training`, acerto otimista)
ou não (pessoa de teste, medida honesta); as sessões do teste de estresse saem marcadas como tal.
Trechos excluídos na coleta não entram. Uso:

    python -m ml.reference_predictions data/experiments/real/<id> --real-dir data/real \\
        --output reports/experimento_real/predictions.json
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
from pathlib import Path

import numpy as np

from ml.experiment import apply_segment_exclusions, dataset_digest, load_stress_records
from ml.prediction_worker import PROCESSING_VERSION, session_timeline
from ml.preprocessing.windowing import load_raw_records_from_path, preprocess_records
from ml.schemas import FEATURE_NAMES
from ml.training.trainer import load_trained_bundle


def build(run_dir, real_dir):
    run, real = Path(run_dir), Path(real_dir)
    manifest = json.loads((run / "manifest.json").read_text(encoding="utf-8"))
    model_path = run / "models" / "best_model.joblib"
    bundle = load_trained_bundle(model_path)
    if manifest["cohort"] != "real" or bundle.experiment_id != manifest["experiment_id"]:
        raise ValueError("O modelo precisa ser o selecionado do experimento real.")
    model_sha = hashlib.sha256(model_path.read_bytes()).hexdigest()
    development = set(manifest["split"]["train_groups"]) | set(manifest["split"]["validation_groups"])
    cohort, _ = apply_segment_exclusions(load_raw_records_from_path(real), real)
    stress, _ = load_stress_records(real)
    sessions = {}
    for record in cohort + stress:
        sessions.setdefault(record.session_id, []).append(record)
    stress_ids = {r.session_id for r in stress}
    items = []
    for session_id, rows in sorted(sessions.items()):
        rows.sort(key=lambda r: (r.ts_ms, r.sample_idx))
        windows = preprocess_records(rows, bundle.preprocessing_config, keep_ambiguous_transitions=True)
        if not windows:
            continue
        last = bundle.estimator.predict_proba(np.asarray([windows[-1].features], dtype=float))[0]
        label = bundle.class_names[int(bundle.estimator.classes_[int(np.argmax(last))])]
        items.append({
            "schema_version": 1, "status": "ready", "source": "ml_reference", "deployment_status": "reference",
            "model_name": bundle.model_name, "model_sha256": model_sha, "experiment_id": manifest["experiment_id"],
            "trained_on": list(bundle.data_origins), "training_cohort": "real", "input_origin": "real",
            "experimental_status": bundle.experimental_status, "feature_names": list(FEATURE_NAMES),
            "physical_validation": "pending", "label": label, "confidence": round(float(last.max()), 4),
            "probabilities": {bundle.class_names[int(c)]: float(p) for c, p in zip(bundle.estimator.classes_, last)},
            "scope": "last_window_of_session", "event_gate_applied": False,
            "message": "Experimento com dados reais (fora da stack): modelo escolhido no experimento real.",
            "session_id": session_id, "participant_id": rows[0].participant_id, "dataset_sha256": dataset_digest(rows),
            "seen_in_training": rows[0].participant_id in development, "stress_test": session_id in stress_ids,
            "processing_version": PROCESSING_VERSION, "window_end_ts_ms": windows[-1].end_ts_ms,
            "samples": len(rows), "windows": len(windows), **session_timeline(bundle, rows, windows),
            "generated_at_iso": dt.datetime.now(dt.timezone.utc).isoformat(),
        })
    return {"schema_version": 1, "status": "ready" if items else "pending", "items": items, "errors": [],
            "physical_validation": "pending", "experiment_id": manifest["experiment_id"]}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("run_dir")
    parser.add_argument("--real-dir", default="data/real")
    parser.add_argument("--output", default="reports/experimento_real/predictions.json")
    args = parser.parse_args(argv)
    result = build(args.run_dir, args.real_dir)
    out = Path(args.output)
    out.write_text(json.dumps(result, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8")
    for item in result["items"]:
        tag = "estresse" if item["stress_test"] else ("vista" if item["seen_in_training"] else "nova")
        print(f"{item['participant_id']} {item['session_id']} [{tag}] acerto {item['window_accuracy']} F1 {item['window_f1_macro']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
