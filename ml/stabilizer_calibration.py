"""Calibração do estabilizador de eventos com dados reais, sem tocar na pessoa de teste.

O estabilizador (confiança mínima, janelas seguidas, cooldown, trava até o repouso) veio do
simulador, onde um gesto dura ~1 s. Com mãos reais, o segurar dura 10 s e o estabilizador original
repete o comando durante o gesto: F1 por episódio baixo mesmo com todos os episódios reconhecidos.

Protocolo (a pessoa de teste e a do teste de estresse ficam fora de toda escolha):

1. **Previsões fora do treino.** Para cada pessoa de desenvolvimento, a MLP do experimento (mesmos
   hiperparâmetros do manifesto) é treinada nas outras pessoas de desenvolvimento e prevê as janelas
   dela. Nenhuma previsão usada na calibração vem de um modelo que viu aquela pessoa.
2. **Grade pequena** de configurações do estabilizador, avaliada nessas previsões.
3. **Critério fixado antes:** maior F1 por episódio (média entre as pessoas, cada pessoa com o mesmo
   peso); empate (3 casas) desfeito por menos comandos indevidos (falsos + duplicados) por minuto de
   gravação. Os minutos somam a duração de cada trecho de captura, sem as pausas de preparo entre
   trechos e sem contar duas vezes as janelas que se sobrepõem.
4. **Congelamento.** A configuração escolhida é aplicada uma única vez ao modelo oficial (o reajustado
   em todo o desenvolvimento) na pessoa de teste e no teste de estresse, junto com a original.

O resultado vai para `reports/experimento_real/estabilizador.json`; `evaluation.json` e o padrão de
`StabilizerConfig` não mudam. Uso:

    python -m ml.stabilizer_calibration data/experiments/real/<id> --real-dir data/real
"""
from __future__ import annotations

import argparse
from dataclasses import asdict
import itertools
import json
from pathlib import Path

import numpy as np

from ml.evaluation.metrics import evaluate_event_level
from ml.experiment import apply_segment_exclusions, load_stress_records
from ml.preprocessing.windowing import load_raw_records_from_path, preprocess_records
from ml.schemas import StabilizerConfig
from ml.training.models import TrainingConfig, build_candidate_models
from ml.training.splitter import windows_to_xy
from ml.training.trainer import load_trained_bundle

MODEL = "mlp_compact"
GRID = {
    "min_confidence": (0.6, 0.7, 0.8, 0.9),
    "min_consecutive_windows": (2, 3, 4, 6),
    "cooldown_ms": (700, 1500, 3000),
    "require_neutral_reset": (False, True),
    "neutral_reset_windows": (1, 3, 6),
}


def grid_configs(grid=GRID):
    keys = list(grid)
    return [StabilizerConfig(**dict(zip(keys, values))) for values in itertools.product(*grid.values())]


class CachedProba:
    """Devolve probabilidades já calculadas: a grade inteira reaproveita uma única passada do modelo."""

    def __init__(self, estimator, windows):
        X = np.asarray([w.features for w in windows], dtype=np.float64)
        probas = estimator.predict_proba(X)
        if list(getattr(estimator, "classes_", range(probas.shape[1]))) != list(range(probas.shape[1])):
            raise ValueError("O modelo precisa conhecer todas as classes, na ordem dos índices.")
        self._table = {row.tobytes(): p for row, p in zip(X, probas)}

    def predict_proba(self, X):
        return np.asarray([self._table[np.asarray(row, dtype=np.float64).tobytes()] for row in X])


def recorded_minutes(records):
    """Minutos gravados por pessoa: soma da duração de cada trecho de captura (sem o preparo)."""
    spans = {}
    for r in records:
        key = (r.participant_id, r.session_id, r.capture_segment)
        lo, hi = spans.get(key, (r.ts_ms, r.ts_ms))
        spans[key] = (min(lo, r.ts_ms), max(hi, r.ts_ms))
    minutes = {}
    for (person, _, _), (lo, hi) in spans.items():
        minutes[person] = minutes.get(person, 0.0) + (hi - lo) / 60000.0
    return minutes


def _summary(event, minutes):
    undue = event["false_activations"] + event["duplicate_activations"]
    return {**event, "minutes": round(minutes, 2),
            "false_per_min": round(event["false_activations"] / minutes, 3) if minutes else None,
            "undue_per_min": round(undue / minutes, 3) if minutes else None}


def evaluate_people(estimators, windows_by_person, minutes, cfg, class_names):
    rows = {p: _summary(evaluate_event_level(estimators[p], ws, class_names, cfg), minutes[p])
            for p, ws in windows_by_person.items()}
    return {"per_person": rows,
            "mean_event_f1": float(np.mean([r["event_f1"] for r in rows.values()])),
            "mean_undue_per_min": float(np.mean([r["undue_per_min"] for r in rows.values()]))}


def out_of_fold_estimators(windows_by_person, base, model=MODEL):
    """Para cada pessoa, o modelo treinado nas demais pessoas de desenvolvimento."""
    estimators = {}
    for person, ws in windows_by_person.items():
        train = [w for other, others in windows_by_person.items() if other != person for w in others]
        X, y = windows_to_xy(train, base.class_names)
        fitted = build_candidate_models(base)[model].fit(X, y)
        estimators[person] = CachedProba(fitted, ws)
    return estimators


def calibrate(windows_by_person, minutes, base, configs=None):
    estimators = out_of_fold_estimators(windows_by_person, base)
    names = base.class_names
    results = [(cfg, evaluate_people(estimators, windows_by_person, minutes, cfg, names))
               for cfg in (configs or grid_configs())]
    # Critério fixado antes: F1 por episódio médio (3 casas); empate → menos comandos indevidos/min.
    best_cfg, best = min(results, key=lambda r: (-round(r[1]["mean_event_f1"], 3), r[1]["mean_undue_per_min"]))
    original = evaluate_people(estimators, windows_by_person, minutes, StabilizerConfig(), names)
    ranking = sorted(results, key=lambda r: (-round(r[1]["mean_event_f1"], 3), r[1]["mean_undue_per_min"]))
    # Quanto vem da trava até o repouso: a melhor configuração que ainda rearma pelo cooldown.
    no_reset_cfg, no_reset = next((c, r) for c, r in ranking if not c.require_neutral_reset)
    return {
        "model": MODEL, "selection": ("max mean per-person event F1 (3 decimals), tie-break min undue commands/min, "
                                    "then the first (simplest) config in grid order"),
        "grid": {k: list(v) for k, v in GRID.items()}, "configs_evaluated": len(results),
        "original": {"config": asdict(StabilizerConfig()), **original},
        "selected": {"config": asdict(best_cfg), **best},
        "best_without_neutral_reset": {"config": asdict(no_reset_cfg), **no_reset},
        "top10": [{"config": asdict(c), "mean_event_f1": round(r["mean_event_f1"], 4),
                   "mean_undue_per_min": round(r["mean_undue_per_min"], 3)} for c, r in ranking[:10]],
    }, best_cfg


def run(run_dir, real_dir):
    run = Path(run_dir)
    manifest = json.loads((run / "manifest.json").read_text(encoding="utf-8"))
    base = TrainingConfig.from_dict(manifest["training"])
    split = manifest["split"]
    development = sorted(set(split["train_groups"]) | set(split["validation_groups"]))
    test = sorted(split["test_groups"])
    kept, _ = apply_segment_exclusions(load_raw_records_from_path(real_dir), real_dir)
    stress_records, _ = load_stress_records(real_dir)
    minutes = recorded_minutes(kept + stress_records)
    windows = preprocess_records(kept)
    by_person = {p: [w for w in windows if w.participant_id == p] for p in development}
    calibration, frozen = calibrate(by_person, minutes, base)

    # Avaliação única, com a configuração congelada, no modelo oficial.
    bundle = load_trained_bundle(run / "models" / "best_model.joblib")
    if bundle.experiment_id != manifest["experiment_id"]:
        raise ValueError("O modelo precisa ser o do experimento informado.")
    held_out = {p: [w for w in windows if w.participant_id == p] for p in test}
    stress_windows = preprocess_records(stress_records)
    held_out.update({p: [w for w in stress_windows if w.participant_id == p]
                     for p in sorted({w.participant_id for w in stress_windows})})
    official = {p: CachedProba(bundle.estimator, ws) for p, ws in held_out.items()}
    frozen_eval = {
        name: evaluate_people(official, held_out, minutes, cfg, bundle.class_names)["per_person"]
        for name, cfg in (("original", StabilizerConfig()), ("selected", frozen))}
    return {
        "experiment_id": manifest["experiment_id"], "model": bundle.model_name,
        "development_groups": development, "test_groups": test,
        "stress_groups": sorted({w.participant_id for w in stress_windows}),
        "calibration": calibration,
        "frozen_evaluation": frozen_eval,
        "note": ("Calibração só com previsões fora do treino de cada pessoa de desenvolvimento; a pessoa "
                 "de teste e o teste de estresse foram avaliados uma única vez, depois de congelar a "
                 "configuração."),
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("run_dir")
    parser.add_argument("--real-dir", default="data/real")
    parser.add_argument("--output", default="reports/experimento_real/estabilizador.json")
    args = parser.parse_args(argv)
    result = run(args.run_dir, args.real_dir)
    Path(args.output).write_text(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
                                 encoding="utf-8")
    cal = result["calibration"]
    print("congelada:", cal["selected"]["config"])
    for tag in ("original", "selected"):
        print(f"[{tag}] dev F1 {cal[tag]['mean_event_f1']:.3f} indevidos/min {cal[tag]['mean_undue_per_min']:.2f}")
        for p, r in {**cal[tag]["per_person"], **result["frozen_evaluation"][tag]}.items():
            print(f"   {p}: {r['matched_episodes']}/{r['true_episodes']} dup {r['duplicate_activations']} "
                  f"falsos {r['false_activations']} ({r['false_by_true_label']}) F1 {r['event_f1']:.3f} "
                  f"indevidos/min {r['undue_per_min']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
