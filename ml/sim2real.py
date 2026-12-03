"""Simulado × real × misto: o que cada fonte de treino rende em pessoas reais que o modelo não viu.

Pergunta: os dados do simulador ajudam quando há poucas pessoas reais? Protocolo (leave-one-group-out
nos participantes REAIS):

- em cada rodada, um participante real fica de fora e é o teste; ele nunca entra em nenhum treino;
- três regimes de treino, avaliados na mesma pessoa de fora:
  - `real`: só os outros participantes reais;
  - `simulado`: só o dataset bootstrap simulado (todos os participantes simulados);
  - `misto`: simulado + os outros participantes reais;
- as mesmas famílias de modelo e os mesmos hiperparâmetros nos três regimes (os do experimento real,
  lidos do manifesto, ou os padrões), para a diferença vir só da fonte de dados.

Saída: F1-macro por rodada e por modelo em cada regime, a média e o desvio entre rodadas e o F1-macro
agregado de todas as janelas de teste com intervalo de 95% por bootstrap de blocos (episódios). Uso:

    python -m ml.sim2real --real-dir data/raw/real --synthetic-dir data/bootstrap \\
        --training-from data/experiments/real/<id>/manifest.json --output reports/experimento_real/sim2real.json
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
from pathlib import Path

import numpy as np
from sklearn.base import clone
from sklearn.metrics import f1_score

from ml.evaluation.metrics import bootstrap_f1_ci, contiguous_label_blocks
from ml.experiment import apply_segment_exclusions, dataset_digest, load_stress_records
from ml.preprocessing.windowing import load_raw_records_from_path, preprocess_records
from ml.schemas import DataOrigin
from ml.training.models import TrainingConfig, build_candidate_models
from ml.training.splitter import windows_to_xy

REGIMES = ("real", "simulado", "misto")


def _fit_predict(prototype, X_train, y_train, X_test):
    try:
        model = clone(prototype).fit(X_train, y_train)
    except ValueError as exc:          # ex.: AdaBoost "worse than random"
        return None, str(exc)[:200]
    return model.predict(X_test), None


def compare_sources(real_windows, synthetic_windows, cfg, *, n_resamples=2000, seed=42, stress_windows=None):
    """Rodadas LOGO nos participantes reais; devolve o resultado serializável em JSON."""
    labels = list(range(len(cfg.class_names)))
    participants = sorted({w.participant_id for w in real_windows})
    if len(participants) < 2:
        raise ValueError("São precisos ao menos 2 participantes reais.")
    X_sim, y_sim = windows_to_xy(synthetic_windows, cfg.class_names)
    candidates = build_candidate_models(cfg)
    folds, pooled = [], {r: {m: {"y": [], "p": [], "w": []} for m in candidates} for r in REGIMES}
    for held_out in participants:
        test = [w for w in real_windows if w.participant_id == held_out]
        others = [w for w in real_windows if w.participant_id != held_out]
        X_test, y_test = windows_to_xy(test, cfg.class_names)
        X_real, y_real = windows_to_xy(others, cfg.class_names)
        train_sets = {"real": (X_real, y_real), "simulado": (X_sim, y_sim),
                      "misto": (np.vstack([X_sim, X_real]), np.concatenate([y_sim, y_real]))}
        fold = {"held_out": held_out, "test_windows": int(len(y_test)), "regimes": {}}
        for regime, (X_train, y_train) in train_sets.items():
            scores = {}
            for name, prototype in candidates.items():
                pred, error = _fit_predict(prototype, X_train, y_train, X_test)
                if pred is None:
                    scores[name] = {"status": "failed", "error": error}
                    continue
                scores[name] = {"status": "evaluated",
                                "f1_macro": float(f1_score(y_test, pred, labels=labels, average="macro", zero_division=0))}
                pooled[regime][name]["y"].append(y_test)
                pooled[regime][name]["p"].append(pred)
                pooled[regime][name]["w"].extend(test)
            fold["regimes"][regime] = {"train_windows": int(len(y_train)), "models": scores}
        folds.append(fold)

    summary = {}
    for regime in REGIMES:
        summary[regime] = {}
        for name in candidates:
            values = [f["regimes"][regime]["models"][name]["f1_macro"] for f in folds
                      if f["regimes"][regime]["models"][name]["status"] == "evaluated"]
            entry = {"valid_folds": len(values),
                     "f1_macro_mean": float(np.mean(values)) if values else None,
                     "f1_macro_std": float(np.std(values)) if values else None}
            data = pooled[regime][name]
            if len(values) == len(folds):
                # Blocos por episódio, em cada pessoa: a mesma reamostragem para todos os regimes e modelos.
                ci = bootstrap_f1_ci(np.concatenate(data["y"]), np.concatenate(data["p"]),
                                     contiguous_label_blocks(data["w"]), n_resamples=n_resamples, seed=seed)
                entry.update({"pooled_f1_macro": ci["point"], "pooled_f1_macro_ci95": ci["ci"],
                              "ci_blocks": ci["n_blocks"]})
            summary[regime][name] = entry
    stress = None
    if stress_windows:
        # Teste de estresse: cada regime treinado com TODOS os participantes da coorte (e/ou o simulado)
        # e avaliado nos participantes fora do protocolo, que nunca entram em treino.
        X_s, y_s = windows_to_xy(stress_windows, cfg.class_names)
        X_all, y_all = windows_to_xy(real_windows, cfg.class_names)
        sets = {"real": (X_all, y_all), "simulado": (X_sim, y_sim),
                "misto": (np.vstack([X_sim, X_all]), np.concatenate([y_sim, y_all]))}
        neutral = cfg.class_names.index("NEUTRAL")
        stress = {"participants": sorted({w.participant_id for w in stress_windows}), "windows": int(len(y_s)),
                  "regimes": {}}
        for regime, (X_train, y_train) in sets.items():
            stress["regimes"][regime] = {}
            for name, prototype in candidates.items():
                pred, error = _fit_predict(prototype, X_train, y_train, X_s)
                stress["regimes"][regime][name] = ({"status": "failed", "error": error} if pred is None else {
                    "f1_macro": float(f1_score(y_s, pred, labels=labels, average="macro", zero_division=0)),
                    "false_activation_rate_neutral": float((pred[y_s == neutral] != neutral).mean())})
    return {"stress_test": stress, "protocol": "leave_one_real_participant_out", "participants": participants, "regimes": list(REGIMES),
            "class_names": list(cfg.class_names), "training_config": cfg.to_dict(), "folds": folds, "summary": summary,
            "caveat": ("Poucos participantes reais: o desvio entre rodadas e o IC por episódios medem a variação "
                       "entre estas pessoas e episódios, não a de uma população.")}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--real-dir", required=True)
    parser.add_argument("--synthetic-dir", default="data/bootstrap")
    parser.add_argument("--training-from", help="manifest.json de um experimento: usa os hiperparâmetros dele.")
    parser.add_argument("--output", required=True)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args(argv)

    real = load_raw_records_from_path(args.real_dir)
    real, exclusions = apply_segment_exclusions(real, args.real_dir)
    stress, _ = load_stress_records(args.real_dir)
    synthetic = load_raw_records_from_path(args.synthetic_dir)
    if {r.data_origin for r in real} != {DataOrigin.REAL_HARDWARE.value}:
        raise ValueError("A pasta real contém dados de outra origem.")
    if {r.data_origin for r in synthetic} != {DataOrigin.SYNTHETIC_SIMULATOR.value}:
        raise ValueError("A pasta simulada contém dados de outra origem.")
    if args.training_from:
        manifest = json.loads(Path(args.training_from).read_text(encoding="utf-8"))
        cfg = TrainingConfig.from_dict(manifest["training"])
    else:
        cfg = TrainingConfig(seed=args.seed, include_extended_candidates=True, include_learned_baseline=True)
    result = compare_sources(preprocess_records(real), preprocess_records(synthetic), cfg, seed=args.seed,
                             stress_windows=preprocess_records(stress) if stress else None)
    result.update({"generated_at_iso": dt.datetime.now(dt.timezone.utc).isoformat(),
                   "real_dataset_sha256": dataset_digest(real), "synthetic_dataset_sha256": dataset_digest(synthetic),
                   "exclusions": exclusions, "training_from": args.training_from})
    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    print(f"Comparativo gravado em {out}")
    for regime in REGIMES:
        line = "  ".join(f"{name}={v['f1_macro_mean']:.3f}" for name, v in result["summary"][regime].items()
                         if v["f1_macro_mean"] is not None)
        print(f"{regime:9s} {line}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
