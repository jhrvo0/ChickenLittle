"""Figuras e tabelas do relatório SBC a partir de um experimento identificado.

Uso: python -m ml.report_assets data/experiments/synthetic/<id> --output reports/figuras-am

Gera, no estilo de `ml/viz.py`:

- `01` a `05`: as figuras de EDA do experimento (copiadas, sem redesenhar);
- `06_ajuste.png`: F1 de treino e de validação por modelo, para ler sobreajuste e subajuste;
- `07_estabilidade.png`: F1 de cada modelo em cada participante deixado de fora (LeaveOneGroupOut);
- `08_matrizes.png`: matrizes de confusão no teste reservado;
- `09_arquitetura.png`: o caminho dos dados na solução;
- `tabelas.json`: estatísticas descritivas, busca de hiperparâmetros, validação cruzada, teste
  reservado, comparação estatística, memória estimada e identificação do experimento.

Nada é recalculado a partir do teste além do que o experimento já registrou; as estatísticas
descritivas usam só os grupos de desenvolvimento. Figuras numeradas de execuções anteriores que
este script não gera mais são apagadas da pasta de saída.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import shutil

SHORT = {"NEUTRAL": "N", "APPROACH": "A", "RETREAT": "R", "HOLD": "H"}
LABELS = {"rule_baseline": "Regras (referência)", "logistic_regression_baseline": "Regressão logística (baseline)",
          "decision_tree": "Árvore de decisão", "random_forest": "Random Forest", "mlp_compact": "MLP",
          "knn": "KNN", "adaboost": "AdaBoost"}
ORDER = ["logistic_regression_baseline", "rule_baseline", "decision_tree", "random_forest", "knn", "adaboost", "mlp_compact"]


def _ordered(names):
    return [n for n in ORDER if n in names] + [n for n in names if n not in ORDER]


def descriptive_statistics(run):
    """Média, desvio-padrão amostral, mínimo, mediana e máximo das 11 features nas janelas de desenvolvimento."""
    import numpy as np
    from ml.preprocessing.windowing import load_raw_records_from_path, preprocess_records
    from ml.schemas import FEATURE_NAMES, PreprocessingConfig
    from ml.training.splitter import split_windows_grouped

    manifest = json.loads((run / "manifest.json").read_text(encoding="utf-8"))
    rows = load_raw_records_from_path(run / "corpus.jsonl")
    windows = preprocess_records(rows, PreprocessingConfig.from_dict(manifest["preprocessing"]))
    split = split_windows_grouped(windows, seed=manifest["seed"])
    assert sorted(split.test_groups) == sorted(manifest["split"]["test_groups"]), "Split diverge do manifesto."
    X = np.array([w.features for w in split.train + split.val], dtype=float)
    # ddof=1: as janelas são uma amostra, e é o mesmo estimador do pandas usado no notebook de EDA.
    return {name: {"mean": float(X[:, i].mean()), "std": float(X[:, i].std(ddof=1)), "min": float(X[:, i].min()),
                   "median": float(np.median(X[:, i])), "max": float(X[:, i].max())}
            for i, name in enumerate(FEATURE_NAMES)}


def _fit_figure(cv, path, n_folds=5):
    """Treino × validação por modelo: a distância entre os dois pontos é a diferença de generalização."""
    import matplotlib.pyplot as plt
    from matplotlib.lines import Line2D
    from ml import viz

    names = sorted((n for n in cv if cv[n].get("train_f1_macro_mean") is not None), key=lambda n: cv[n]["f1_macro_mean"])
    fig, ax = plt.subplots(figsize=(7.2, 0.36 * len(names) + 1.15))
    for y, name in enumerate(names):
        train, val, std = cv[name]["train_f1_macro_mean"], cv[name]["f1_macro_mean"], cv[name]["f1_macro_std"]
        ax.plot([val, train], [y, y], color=viz.AXIS, linewidth=2, zorder=2)
        ax.errorbar(val, y, xerr=std, fmt="none", ecolor=viz.ACCENT, elinewidth=1.4, capsize=3, zorder=3)
        ax.plot(train, y, "o", markersize=8, markerfacecolor=viz.SURFACE, markeredgecolor=viz.INK_SECONDARY, markeredgewidth=1.6, zorder=4)
        ax.plot(val, y, "o", markersize=8.5, color=viz.ACCENT, markeredgecolor=viz.SURFACE, markeredgewidth=1.5, zorder=5)
        ax.text(1.035, y, f"{viz.pt(val, 3)}  ·  dif. {viz.pt(train - val, 3)}", va="center", ha="left", fontsize=9, color=viz.INK)
    ax.set_yticks(range(len(names)), [LABELS.get(n, n) for n in names])
    ax.set_xlim(0, 1.02)
    ax.set_ylim(-0.6, len(names) - 0.4)
    viz.decimal_comma(ax.xaxis, 1)
    ax.set_xlabel(f"F1-macro na validação cruzada agrupada por participante ({n_folds} folds)")
    ax.grid(axis="x")
    ax.grid(axis="y", visible=False)
    ax.text(1.035, len(names) - 0.35, "validação  ·  treino − validação", va="bottom", ha="left", fontsize=8, color=viz.INK_SECONDARY)
    ax.legend(handles=[
        Line2D([], [], marker="o", linestyle="", markersize=8, markerfacecolor=viz.SURFACE, markeredgecolor=viz.INK_SECONDARY,
               markeredgewidth=1.6, label="treino (média dos folds)"),
        Line2D([], [], marker="o", linestyle="-", color=viz.ACCENT, markersize=8, markeredgecolor=viz.SURFACE,
               label="validação (média ± desvio entre folds)")],
        loc="upper left", bbox_to_anchor=(0, -0.21), ncols=2)
    fig.savefig(path)
    plt.close(fig)


def _stability_figure(logo, path):
    """Um ponto por participante deixado de fora: quanto o resultado depende de quem ficou na validação."""
    import matplotlib.pyplot as plt
    from matplotlib.lines import Line2D
    from ml import viz

    models = logo["models"]
    names = sorted((n for n in models if models[n].get("f1_macro_mean") is not None), key=lambda n: models[n]["f1_macro_mean"])
    scores = {n: [f["f1_macro"] for f in models[n]["folds"] if f.get("f1_macro") is not None] for n in names}
    low = min(min(values) for values in scores.values())
    left = max(0.0, int(low * 10) / 10 - 0.05)
    fig, ax = plt.subplots(figsize=(7.2, 0.36 * len(names) + 1.15))
    for y, name in enumerate(names):
        values = scores[name]
        # Deslocamento vertical fixo por fold, só para pontos com o mesmo valor não se esconderem.
        offsets = [((i % 5) - 2) * 0.07 for i in range(len(values))]
        ax.plot(values, [y + o for o in offsets], "o", markersize=5, color=viz.CONTEXT, alpha=0.9, markeredgecolor=viz.SURFACE,
                markeredgewidth=0.6, zorder=3)
        mean, std = models[name]["f1_macro_mean"], models[name]["f1_macro_std"]
        ax.plot([mean, mean], [y - 0.3, y + 0.3], color=viz.ACCENT, linewidth=2.4, zorder=4)
        ax.text(1.025, y, f"{viz.pt(mean, 3)} ± {viz.pt(std, 3)}", va="center", ha="left", fontsize=9, color=viz.INK)
    ax.set_yticks(range(len(names)), [LABELS.get(n, n) for n in names])
    ax.set_xlim(left, 1.01)
    ax.set_ylim(-0.6, len(names) - 0.4)
    viz.decimal_comma(ax.xaxis, 1)
    ax.set_xlabel(f"F1-macro com um participante de fora por vez (LeaveOneGroupOut, {logo['n_splits']} folds)")
    ax.grid(axis="x")
    ax.grid(axis="y", visible=False)
    ax.text(1.025, len(names) - 0.35, "média ± desvio", va="bottom", ha="left", fontsize=8, color=viz.INK_SECONDARY)
    ax.legend(handles=[
        Line2D([], [], marker="o", linestyle="", markersize=5, color=viz.CONTEXT, label="um fold (um participante de fora)"),
        Line2D([], [], marker="|", linestyle="", markersize=12, markeredgewidth=2.4, color=viz.ACCENT, label="média dos folds")],
        loc="upper left", bbox_to_anchor=(0, -0.21), ncols=2)
    fig.savefig(path)
    plt.close(fig)


def _confusion_figure(report, classes, path):
    """Matrizes de confusão do teste reservado, uma por modelo, com a cor normalizada por linha."""
    import matplotlib.pyplot as plt
    import numpy as np
    from ml import viz

    models = sorted(report["models"], key=lambda n: -report["models"][n]["test_f1_macro"])
    cols = 4
    rows_n = int(np.ceil(len(models) / cols))
    fig, axes = plt.subplots(rows_n, cols, figsize=(7.2, 2.05 * rows_n))
    ticks = [SHORT.get(c, c) for c in classes]
    cmap = viz.sequential_cmap()
    for ax in axes.flat:
        ax.axis("off")
    for ax, name in zip(axes.flat, models):
        matrix = np.array(report["models"][name]["confusion_matrix"], dtype=float)
        share = matrix / np.maximum(matrix.sum(axis=1, keepdims=True), 1)
        ax.axis("on")
        ax.grid(False)
        ax.imshow(share, cmap=cmap, vmin=0, vmax=1)
        title = LABELS.get(name, name).replace(" (baseline)", "").replace(" (referência)", "")
        ax.set_title(f"{title}\nF1 {viz.pt(report['models'][name]['test_f1_macro'], 3)}", fontsize=8)
        ax.set_xticks(range(len(classes)), ticks, fontsize=7)
        ax.set_yticks(range(len(classes)), ticks, fontsize=7)
        for spine in ax.spines.values():
            spine.set_visible(False)
        for i, line in enumerate(matrix):
            for j, value in enumerate(line):
                ax.text(j, i, str(int(value)), ha="center", va="center", fontsize=7,
                        color=viz.SURFACE if share[i, j] > 0.55 else viz.INK)
    if len(models) < rows_n * cols:
        note = list(axes.flat)[len(models)]
        note.text(0.02, 0.62, "linha: gesto real\ncoluna: gesto previsto\n\nN repouso · A aproximar\nR afastar · H segurar\n\ncor: fração da linha",
                  fontsize=7.5, color=viz.INK_SECONDARY, va="center", ha="left", linespacing=1.5, transform=note.transAxes)
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)


def _architecture_figure(path):
    """Caminho dos dados na stack Docker: aquisição, MQTT, banco, pipeline, rastreamento, API e dashboard."""
    import matplotlib.pyplot as plt
    from matplotlib.patches import FancyArrowPatch, FancyBboxPatch, Rectangle
    from ml import viz

    fig, ax = plt.subplots(figsize=(7.2, 4.3))
    ax.set_xlim(0, 100)
    ax.set_ylim(0, 60)
    ax.axis("off")
    ax.add_patch(Rectangle((0.6, 0.8), 98.8, 58.4, fill=False, edgecolor=viz.AXIS, linewidth=1.0, linestyle=(0, (4, 3))))
    ax.text(2.4, 56.6, "Docker Compose · um comando: docker compose up --build", fontsize=7.5, color=viz.INK_SECONDARY, va="center")

    def box(x, y, w, h, title, lines, accent=False):
        ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.2,rounding_size=1.0", facecolor="#eef4fc" if accent else viz.SURFACE,
                                    edgecolor=viz.ACCENT if accent else viz.INK_SECONDARY, linewidth=1.2 if accent else 0.9))
        ax.text(x + w / 2, y + h - 2.6, title, fontsize=8.5, fontweight="semibold", color=viz.INK, ha="center", va="center")
        ax.text(x + w / 2, y + (h - 4.8) / 2, "\n".join(lines), fontsize=6.8, color=viz.INK_SECONDARY, ha="center", va="center", linespacing=1.4)

    def arrow(start, end, text="", at=None, both=False):
        ax.add_patch(FancyArrowPatch(start, end, arrowstyle="<|-|>" if both else "-|>", mutation_scale=9, linewidth=1.0,
                                     color=viz.INK_SECONDARY, shrinkA=1.2, shrinkB=1.2))
        if text:
            x, y = at or ((start[0] + end[0]) / 2, (start[1] + end[1]) / 2 + 1.4)
            ax.text(x, y, text, fontsize=6.6, color=viz.INK_SECONDARY, ha="center", va="center")

    # Aquisição e armazenamento
    box(2, 42, 21, 11, "Dispositivo", ["ESP32 ou simulador", "1 leitura a cada 70 ms"])
    box(29, 42, 18, 11, "Broker MQTT", ["Mosquitto · QoS 1", "fila durável"])
    box(53, 42, 19, 11, "Consumidor", ["valida e deduplica", "confirma após gravar"])
    box(78, 42, 20, 11, "PostgreSQL", ["leituras · sessões", "Airflow · MLflow"], accent=True)
    # Pipeline, modelo e uso
    box(2, 20, 34, 13, "Airflow · a cada 15 min", ["ingestão → preparação → dados novos?", "→ treino e validação → publicação"], accent=True)
    box(47, 20, 21, 13, "API de inferência", ["modelo publicado", "previsões · monitor"])
    box(79, 20, 19, 13, "Dashboard", ["MotionLab · 4 níveis", "tempo de execução"])
    box(2, 3.5, 34, 10.5, "MLflow", ["3 experimentos · parâmetros, métricas,", "artefatos · Model Registry"])

    arrow((23, 47.5), (29, 47.5), "MQTT")
    arrow((47, 47.5), (53, 47.5))
    arrow((72, 47.5), (78, 47.5), "SQL")
    arrow((81, 42), (30, 33), "sessões rotuladas", at=(50, 39.6))
    arrow((90, 42), (62, 33), "leituras ao vivo", at=(84.5, 37.2))
    arrow((36, 26.5), (47, 26.5), "modelo")
    arrow((68, 26.5), (79, 26.5), "HTTP")
    arrow((19, 20), (19, 14), "registra e consulta", at=(28.5, 17), both=True)
    fig.savefig(path)
    plt.close(fig)


REGIME_COLORS = {"simulado": "#9c9c9c", "real": "#257de0", "misto": "#0e3d7e"}
REGIME_LABELS = {"simulado": "só simulado", "real": "só real", "misto": "simulado + real"}


def _sim2real_figure(result, path):
    """F1-macro agregado nas pessoas reais deixadas de fora, por modelo e fonte de treino, com IC 95%."""
    import matplotlib.pyplot as plt
    from matplotlib.lines import Line2D
    from ml import viz

    summary = result["summary"]
    names = sorted(summary["real"], key=lambda n: summary["real"][n].get("pooled_f1_macro") or 0)
    offsets = {"simulado": -0.22, "real": 0.0, "misto": 0.22}
    fig, ax = plt.subplots(figsize=(7.2, 0.5 * len(names) + 1.2))
    for y, name in enumerate(names):
        for regime, dy in offsets.items():
            entry = summary[regime][name]
            if entry.get("pooled_f1_macro") is None:
                continue
            low, high = entry["pooled_f1_macro_ci95"]
            ax.errorbar(entry["pooled_f1_macro"], y + dy, xerr=[[entry["pooled_f1_macro"] - low], [high - entry["pooled_f1_macro"]]],
                        fmt="o", color=REGIME_COLORS[regime], markersize=6, elinewidth=1.3, capsize=2.5, zorder=3)
        ax.text(1.03, y, " · ".join(viz.pt(summary[r][name]["pooled_f1_macro"], 2) for r in offsets),
                va="center", ha="left", fontsize=8.5, color=viz.INK)
    ax.set_yticks(range(len(names)), [LABELS.get(n, n) for n in names])
    ax.set_xlim(0, 1.02)
    ax.set_ylim(-0.6, len(names) - 0.4)
    viz.decimal_comma(ax.xaxis, 1)
    ax.set_xlabel(f"F1-macro nas pessoas reais deixadas de fora ({len(result['participants'])} rodadas, IC 95% por episódios)")
    ax.grid(axis="x")
    ax.grid(axis="y", visible=False)
    ax.text(1.03, len(names) - 0.35, "simulado · real · misto", va="bottom", ha="left", fontsize=8, color=viz.INK_SECONDARY)
    ax.legend(handles=[Line2D([], [], marker="o", linestyle="", color=REGIME_COLORS[r], label=REGIME_LABELS[r]) for r in offsets],
              loc="upper left", bbox_to_anchor=(0, -0.13), ncols=3)
    fig.savefig(path)
    plt.close(fig)


def _real_trace_figure(run, manifest, path):
    """Um trecho de cada gesto de uma pessoa real: o movimento contínuo e as leituras falsas do sensor."""
    import matplotlib.pyplot as plt
    from ml import viz
    from ml.preprocessing.windowing import load_raw_records_from_path

    rows = [r for r in load_raw_records_from_path(run / "corpus.jsonl") if r.capture_segment is not None]
    sessions = sorted({r.session_id for r in rows})
    session = next((s for s in sessions if "p03" in s), sessions[0])
    rows = [r for r in rows if r.session_id == session]
    wanted, picked = ["APPROACH", "RETREAT", "HOLD"], {}
    for r in rows:
        if r.label in wanted and r.label not in picked:
            picked[r.label] = r.capture_segment
    picked["NEUTRAL"] = next(r.capture_segment for r in rows if r.label == "NEUTRAL")
    fig, axes = plt.subplots(1, 4, figsize=(7.4, 2.4), sharey=True)
    for ax, label in zip(axes, ["NEUTRAL", "APPROACH", "RETREAT", "HOLD"]):
        seg = [r for r in rows if r.capture_segment == picked[label]][:40]
        t = [(r.ts_ms - seg[0].ts_ms) / 1000 for r in seg]
        d = [r.distance_cm if r.distance_cm is not None else float("nan") for r in seg]
        ax.plot(t, d, "-", color=viz.AXIS, linewidth=1, zorder=1)
        ax.plot(t, d, "o", color=viz.CLASS_COLORS[label], markersize=3.2, zorder=2)
        ax.set_title(viz.CLASS_LABELS[label].split(" · ")[1], fontsize=9.5)
        ax.set_xlabel("tempo (s)")
        viz.decimal_comma(ax.xaxis, 1)
    axes[0].set_ylabel("distância (cm)")
    axes[0].set_ylim(0, 240)
    fig.savefig(path)
    plt.close(fig)


def build(run_dir, output):
    import matplotlib
    matplotlib.use("Agg")
    from ml import viz

    run, out = Path(run_dir), Path(output)
    out.mkdir(parents=True, exist_ok=True)
    manifest = json.loads((run / "manifest.json").read_text(encoding="utf-8"))
    report = json.loads((run / "evaluation.json").read_text(encoding="utf-8"))
    if manifest["status"] != "complete":
        raise ValueError("Relatório exige experimento completo.")
    viz.apply_style()

    produced = set()
    for figure in manifest["eda"]["figures"]:
        source = (run / figure["path"]).with_suffix(".png")
        shutil.copyfile(source, out / source.name)
        produced.add(source.name)

    validation = manifest["validation"]
    _fit_figure(validation["group_kfold"]["models"], out / "06_ajuste.png", validation["group_kfold"].get("n_splits", 5))
    produced.add("06_ajuste.png")
    if validation["leave_one_group_out"].get("models"):
        _stability_figure(validation["leave_one_group_out"], out / "07_estabilidade.png")
        produced.add("07_estabilidade.png")
    _confusion_figure(report, manifest["training"]["class_names"], out / "08_matrizes.png")
    produced.add("08_matrizes.png")
    if manifest["cohort"] == "real":
        _real_trace_figure(run, manifest, out / "09_sessao_real.png")
        produced.add("09_sessao_real.png")
        sim2real = _find_sim2real(run, out)
        if sim2real is not None:
            _sim2real_figure(sim2real, out / "10_simulado_real.png")
            produced.add("10_simulado_real.png")
    else:
        sim2real = None
        _architecture_figure(out / "09_arquitetura.png")
        produced.add("09_arquitetura.png")
    # Figuras numeradas de execuções anteriores, com outros nomes, não ficam misturadas às atuais.
    for stale in out.glob("*.png"):
        if re.fullmatch(r"\d\d_.+\.png", stale.name) and stale.name not in produced:
            stale.unlink()

    search = manifest.get("hyperparameter_search", {})
    environment = manifest.get("environment", {})
    tables = {
        "experiment_id": manifest["experiment_id"], "dataset_sha256": manifest["dataset_sha256"],
        "git_head": environment.get("git_head"), "git_dirty": environment.get("git_dirty"),
        "samples": manifest["samples"], "windows": manifest["windows"], "split": manifest["split"],
        "class_distribution_development": manifest["eda"]["class_distribution"],
        "descriptive_statistics_development": descriptive_statistics(run),
        "hyperparameter_profile": search.get("profile"),
        # A grade avaliada e os vencedores na borda vão junto: a Tabela 2 do relatório é conferida contra eles.
        "hyperparameter_search": {name: {"best_params": fam.get("best_params"), "best_cv_f1_macro": fam.get("best_cv_f1_macro"),
                                         "combinations": fam.get("evaluated_combinations"),
                                         "search_space": fam.get("search_space"), "boundary_hits": fam.get("boundary_hits")}
                                  for name, fam in search.get("models", {}).items()},
        "cross_validation": {method: {"method": validation[method].get("method"),
                                      "n_splits": validation[method].get("n_splits"),
                                      "models": {n: {k: m.get(k) for k in ("f1_macro_mean", "f1_macro_std", "train_f1_macro_mean",
                                                                         "generalization_gap", "fit_diagnosis")}
                                                 for n, m in validation[method].get("models", {}).items()}}
                             for method in ("group_kfold", "leave_one_group_out") if validation[method].get("models")},
        "holdout": {n: {"f1_macro": m["test_f1_macro"], "accuracy": m["accuracy"],
                        "f1_macro_ci95": m.get("test_f1_macro_ci95"),
                        "far_neutral": m.get("false_activation_rate_neutral"),
                        "memory_flash_bytes": (m.get("memory") or {}).get("estimated_esp32_flash_bytes"),
                        "per_class": m["per_class"], "confusion_matrix": m["confusion_matrix"]}
                    for n, m in report["models"].items()},
        "selected_vs_baseline_test_diff": report.get("selected_vs_baseline_test_diff"),
        "model_comparison": manifest.get("model_comparison"),
        "selected_model": manifest["selected_model"], "export": manifest.get("export"),
        "figures": sorted(produced),
        "cohort": manifest["cohort"], "exclusions": manifest.get("exclusions", []), "refit": manifest.get("refit"),
        "stress_test": manifest.get("stress_test"),
        "sim2real": None if sim2real is None else {"participants": sim2real["participants"], "summary": sim2real["summary"],
                                                    "per_person": {r: {n: [f["regimes"][r]["models"][n].get("f1_macro") for f in sim2real["folds"]]
                                                                       for n in sim2real["summary"][r]} for r in sim2real["regimes"]},
                                                    "stress_test": sim2real.get("stress_test")},
    }
    (out / "tabelas.json").write_text(json.dumps(tables, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return out


def _find_sim2real(run, out):
    for candidate in (run / "sim2real.json", out.parent / "experimento_real" / "sim2real.json"):
        if candidate.is_file():
            return json.loads(candidate.read_text(encoding="utf-8"))
    return None


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_dir")
    parser.add_argument("--output", default="reports/figuras-am")
    args = parser.parse_args(argv)
    print(build(args.run_dir, args.output))


if __name__ == "__main__":
    main()
