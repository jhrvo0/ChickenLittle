"""Simulado × real × misto: o que cada fonte de treino rende em pessoas reais que o modelo não viu.

Pergunta: os dados do simulador ajudam quando há poucas pessoas reais? Protocolo (leave-one-group-out
nos participantes REAIS):

- em cada rodada, um participante real fica de fora e é o teste; ele nunca entra em nenhum treino;
- três regimes de treino, avaliados na mesma pessoa de fora:
  - `real`: só os outros participantes reais;
  - `simulado`: só o dataset bootstrap simulado (todos os participantes simulados);
  - `misto`: simulado + os outros participantes reais;
- as mesmas famílias de modelo nos três regimes. Com `--tune compact` (o usado no relatório), os
  hiperparâmetros de cada família são escolhidos por Grid Search **dentro de cada rodada e regime**, só
  com os dados de treino daquela rodada (validação aninhada: a pessoa de fora não influencia a
  configuração). Sem `--tune`, todos usam uma configuração fixa (`--training-from` ou os padrões).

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


def _run_regime(train_windows, tests, cfg, tune_profile):
    """Ajusta os candidatos em `train_windows` e prevê cada conjunto de `tests` ({chave: janelas}).

    Com `tune_profile`, os hiperparâmetros de cada família são escolhidos antes, por Grid Search com
    validação cruzada agrupada por participante **só nas janelas de treino desta rodada**: a pessoa de
    teste não influencia a configuração (validação aninhada).
    """
    import os
    for var in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
        os.environ.setdefault(var, "1")
    chosen = None
    if tune_profile:
        from ml.validation import search_hyperparameters
        cfg, search = search_hyperparameters(train_windows, cfg, "participant_id", method="grid", profile=tune_profile)
        chosen = {name: family.get("best_params") for name, family in search["models"].items()}
    X_train, y_train = windows_to_xy(train_windows, cfg.class_names)
    out = {"params": chosen, "train_windows": int(len(y_train)), "predictions": {}}
    for key, windows in tests.items():
        X_test, _ = windows_to_xy(windows, cfg.class_names)
        out["predictions"][key] = {name: _fit_predict(prototype, X_train, y_train, X_test)
                                   for name, prototype in build_candidate_models(cfg).items()}
    return out


def compare_sources(real_windows, synthetic_windows, cfg, *, n_resamples=2000, seed=42, stress_windows=None,
                    tune_profile=None, workers=1):
    """Rodadas LOGO nos participantes reais; devolve o resultado serializável em JSON.

    `tune_profile` ("compact" ou "full") liga a escolha de hiperparâmetros dentro de cada rodada e
    regime; sem ele, todos os regimes usam a configuração fixa `cfg`.
    """
    labels = list(range(len(cfg.class_names)))
    participants = sorted({w.participant_id for w in real_windows})
    if len(participants) < 2:
        raise ValueError("São precisos ao menos 2 participantes reais.")
    names = list(build_candidate_models(cfg))
    tests = {p: [w for w in real_windows if w.participant_id == p] for p in participants}
    stress_key = "__stress__"
    sim_tests = dict(tests, **({stress_key: stress_windows} if stress_windows else {}))
    # Tarefas independentes: o regime simulado treina sempre no mesmo conjunto, então roda uma vez só e
    # prevê todas as pessoas (e o estresse); real e misto rodam uma vez por pessoa de fora.
    jobs = {("simulado", None): (list(synthetic_windows), sim_tests)}
    for held_out in participants:
        others = [w for w in real_windows if w.participant_id != held_out]
        jobs[("real", held_out)] = (others, {held_out: tests[held_out]})
        jobs[("misto", held_out)] = (list(synthetic_windows) + others, {held_out: tests[held_out]})
    if stress_windows:
        jobs[("real", stress_key)] = (list(real_windows), {stress_key: stress_windows})
        jobs[("misto", stress_key)] = (list(synthetic_windows) + list(real_windows), {stress_key: stress_windows})
    if workers > 1:
        from concurrent.futures import ProcessPoolExecutor
        with ProcessPoolExecutor(max_workers=workers) as pool:
            futures = {key: pool.submit(_run_regime, train, test, cfg, tune_profile) for key, (train, test) in jobs.items()}
            results = {key: future.result() for key, future in futures.items()}
    else:
        results = {key: _run_regime(train, test, cfg, tune_profile) for key, (train, test) in jobs.items()}

    def prediction(regime, held_out):
        job = results[("simulado", None)] if regime == "simulado" else results[(regime, held_out)]
        return job, job["predictions"][held_out]

    folds, pooled = [], {r: {m: {"y": [], "p": [], "w": []} for m in names} for r in REGIMES}
    for held_out in participants:
        _, y_test = windows_to_xy(tests[held_out], cfg.class_names)
        fold = {"held_out": held_out, "test_windows": int(len(y_test)), "regimes": {}}
        for regime in REGIMES:
            job, preds = prediction(regime, held_out)
            scores = {}
            for name in names:
                pred, error = preds[name]
                if pred is None:
                    scores[name] = {"status": "failed", "error": error}
                    continue
                scores[name] = {"status": "evaluated",
                                "f1_macro": float(f1_score(y_test, pred, labels=labels, average="macro", zero_division=0))}
                pooled[regime][name]["y"].append(y_test)
                pooled[regime][name]["p"].append(pred)
                pooled[regime][name]["w"].extend(tests[held_out])
            fold["regimes"][regime] = {"train_windows": job["train_windows"], "models": scores,
                                       "hyperparameters": job["params"]}
        folds.append(fold)

    summary = {}
    for regime in REGIMES:
        summary[regime] = {}
        for name in names:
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
        _, y_s = windows_to_xy(stress_windows, cfg.class_names)
        neutral = cfg.class_names.index("NEUTRAL")
        stress = {"participants": sorted({w.participant_id for w in stress_windows}), "windows": int(len(y_s)),
                  "regimes": {}}
        for regime in REGIMES:
            job = results[("simulado", None)] if regime == "simulado" else results[(regime, stress_key)]
            stress["regimes"][regime] = {}
            for name in names:
                pred, error = job["predictions"][stress_key][name]
                stress["regimes"][regime][name] = ({"status": "failed", "error": error} if pred is None else {
                    "f1_macro": float(f1_score(y_s, pred, labels=labels, average="macro", zero_division=0)),
                    "false_activation_rate_neutral": float((pred[y_s == neutral] != neutral).mean())})
    return {"stress_test": stress, "protocol": "leave_one_real_participant_out", "participants": participants, "regimes": list(REGIMES),
            "hyperparameter_selection": ("nested_grid_search_per_fold_and_regime" if tune_profile else "fixed_from_config"),
            "search_profile": tune_profile,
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
    parser.add_argument("--tune", choices=("compact", "full"),
                        help="Escolhe os hiperparâmetros dentro de cada rodada e regime (validação aninhada).")
    parser.add_argument("--workers", type=int, default=1, help="Processos em paralelo (rodadas independentes).")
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
                             stress_windows=preprocess_records(stress) if stress else None,
                             tune_profile=args.tune, workers=args.workers)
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
