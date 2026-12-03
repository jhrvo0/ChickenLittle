"""Robustez do experimento com dados reais: sementes, exclusões e ablação da velocidade de pico.

Três perguntas, todas com a configuração de hiperparâmetros já escolhida no experimento real (o
manifesto) e com a mesma pessoa de teste dele:

1. **Sementes.** Quanto o F1 na pessoa de teste varia só com a inicialização do modelo e a ordem das
   janelas de treino? Cada semente embaralha as janelas de desenvolvimento e inicializa o modelo.
2. **Exclusões.** Os trechos excluídos na coleta (rótulo trocado, mão fora do cone) inflavam o resultado?
   Recoloca esses trechos (a pessoa do teste de estresse continua fora) e repete as sementes.
3. **Velocidade de pico.** Quanto da perda de quem treina só com o simulado vem de `v_peak`? Repete a
   rodada "só simulado" do comparativo (cada pessoa real de fora) com e sem esse atributo.

Uso:

    python -m ml.robustness --manifest reports/experimento_real/manifest.json --real-dir data/real \\
        --synthetic-dir data/bootstrap --output reports/experimento_real/robustez.json
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import random

import numpy as np
from sklearn.base import clone
from sklearn.metrics import f1_score

from ml.experiment import apply_segment_exclusions, load_stress_records
from ml.preprocessing.windowing import load_raw_records_from_path, preprocess_records
from ml.schemas import FEATURE_NAMES
from ml.training.models import TrainingConfig, build_candidate_models
from ml.training.splitter import windows_to_xy

SEEDS = tuple(range(10))


def _f1(y, pred, n):
    return float(f1_score(y, pred, labels=list(range(n)), average="macro", zero_division=0))


def _fit(model, X, y):
    try:
        return model.fit(X, y)
    except ValueError:      # ex.: AdaBoost "worse than random"
        return None


def seed_variation(dev_windows, test_windows, base, seeds=SEEDS):
    """F1 na pessoa de teste por modelo, para cada semente (ordem das janelas + inicialização)."""
    from dataclasses import replace

    n = len(base.class_names)
    X_test, y_test = windows_to_xy(test_windows, base.class_names)
    scores = {}
    for seed in seeds:
        shuffled = list(dev_windows)
        random.Random(seed).shuffle(shuffled)
        X, y = windows_to_xy(shuffled, base.class_names)
        for name, model in build_candidate_models(replace(base, seed=seed)).items():
            fitted = _fit(model, X, y)
            if fitted is not None:
                scores.setdefault(name, []).append(_f1(y_test, fitted.predict(X_test), n))
    return {name: {"seeds": list(seeds), "f1_macro": values, "mean": float(np.mean(values)),
                   "std": float(np.std(values)), "min": float(np.min(values)), "max": float(np.max(values))}
            for name, values in scores.items()}


def velocity_ablation(real_windows, synthetic_windows, base, drop=("v_peak",)):
    """Treino só no simulado, teste em cada pessoa real: F1 com todos os atributos e sem `drop`."""
    n = len(base.class_names)
    keep = [i for i, name in enumerate(FEATURE_NAMES) if name not in drop]
    X_sim, y_sim = windows_to_xy(synthetic_windows, base.class_names)
    people = sorted({w.participant_id for w in real_windows})
    result = {}
    for name, prototype in build_candidate_models(base).items():
        if name == "rule_baseline":
            continue        # regras fixas leem os atributos por posição e não aprendem: não há o que ablar
        full, ablated = clone(prototype), clone(prototype)
        full, ablated = _fit(full, X_sim, y_sim), _fit(ablated, X_sim[:, keep], y_sim)
        rows = {}
        for person in people:
            X, y = windows_to_xy([w for w in real_windows if w.participant_id == person], base.class_names)
            rows[person] = {"todos": None if full is None else _f1(y, full.predict(X), n),
                            "sem": None if ablated is None else _f1(y, ablated.predict(X[:, keep]), n)}
        values = {k: [r[k] for r in rows.values() if r[k] is not None] for k in ("todos", "sem")}
        result[name] = {"per_person": rows, **{f"mean_{k}": (float(np.mean(v)) if v else None) for k, v in values.items()}}
    return {"dropped": list(drop), "models": result}


def run(manifest_path, real_dir, synthetic_dir):
    manifest = json.loads(Path(manifest_path).read_text(encoding="utf-8"))
    base = TrainingConfig.from_dict(manifest["training"])
    split = manifest["split"]
    development, test = set(split["train_groups"]) | set(split["validation_groups"]), set(split["test_groups"])
    raw = load_raw_records_from_path(real_dir)
    kept, exclusions = apply_segment_exclusions(raw, real_dir)
    stress_ids = {r.participant_id for r in load_stress_records(real_dir)[0]}
    windows = preprocess_records(kept)
    dev = [w for w in windows if w.participant_id in development]
    tested = [w for w in windows if w.participant_id in test]
    # Sensibilidade às exclusões: tudo de volta, menos a pessoa do teste de estresse.
    restored = preprocess_records([r for r in raw if r.participant_id not in stress_ids])
    dev_restored = [w for w in restored if w.participant_id in development]
    synthetic = preprocess_records(load_raw_records_from_path(synthetic_dir))
    real_cohort = [w for w in windows if w.participant_id not in stress_ids]
    return {
        "experiment_id": manifest["experiment_id"], "test_groups": sorted(test), "development_groups": sorted(development),
        "seed_variation": seed_variation(dev, tested, base),
        "exclusion_sensitivity": {
            "excluded_segments": [e for e in exclusions if "capture_segment" in e],
            "with_exclusions": seed_variation(dev, tested, base),
            "segments_restored": seed_variation(dev_restored, tested, base),
            "note": "A pessoa de teste não tem trechos excluídos; muda só o desenvolvimento."},
        "velocity_ablation": {"v_peak": velocity_ablation(real_cohort, synthetic, base, ("v_peak",)),
                              "v_peak_v_mean": velocity_ablation(real_cohort, synthetic, base, ("v_peak", "v_mean"))},
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--manifest", default="reports/experimento_real/manifest.json")
    parser.add_argument("--real-dir", default="data/real")
    parser.add_argument("--synthetic-dir", default="data/bootstrap")
    parser.add_argument("--output", default="reports/experimento_real/robustez.json")
    args = parser.parse_args(argv)
    result = run(args.manifest, args.real_dir, args.synthetic_dir)
    Path(args.output).write_text(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    for name, s in result["seed_variation"].items():
        restored = result["exclusion_sensitivity"]["segments_restored"][name]
        abl = result["velocity_ablation"]["v_peak"]["models"].get(name)
        tail = f"  só simulado {abl['mean_todos']:.3f} → sem v_peak {abl['mean_sem']:.3f}" if abl else ""
        print(f"{name:28s} sementes {s['mean']:.3f}±{s['std']:.3f} [{s['min']:.3f}; {s['max']:.3f}]  "
              f"recolocando trechos {restored['mean']:.3f}{tail}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
