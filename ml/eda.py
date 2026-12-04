"""Cinco figuras de EDA de cada experimento, com interpretação, sem examinar o holdout.

As figuras seguem o estilo de `ml/viz.py` (uma cor fixa por gesto) e são gravadas em SVG e PNG.
A análise exploratória completa, com código e tabelas, está em `notebooks/01_eda_bootstrap.ipynb`.
"""
from __future__ import annotations

from collections import Counter
from pathlib import Path

import numpy as np

from ml.schemas import CORE_GESTURE_CLASSES, FEATURE_NAMES

ORIGIN_NOTE = {"real": "Dados reais", "synthetic": "Dados simulados", "demo": "Dados simulados (demonstração)"}


def generate_eda(records, windows, output_dir, cohort):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    from ml import viz

    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    figures = []
    classes = list(CORE_GESTURE_CLASSES)
    colors = [viz.CLASS_COLORS[c] for c in classes]
    note = f"{ORIGIN_NOTE.get(cohort, cohort)} · participantes de desenvolvimento"

    def save(fig, name, interpretation):
        fig.text(0.995, 0.995, note, ha="right", va="top", fontsize=7, color=viz.INK_SECONDARY)
        fig.savefig(out / f"{name}.svg", metadata={"Date": None})
        fig.savefig(out / f"{name}.png", dpi=200)
        plt.close(fig)
        figures.append({"path": f"eda/{name}.svg", "interpretation": interpretation})

    with matplotlib.rc_context():
        viz.apply_style()
        plt.rcParams.update({"font.size": 9, "axes.titlesize": 10, "axes.labelsize": 9})

        # 1. Janelas por classe
        per_class = Counter(w.label for w in windows)
        counts = [per_class[c] for c in classes]
        total = max(1, sum(counts))
        fig, ax = plt.subplots(figsize=(6.4, 3.0))
        viz.bars(ax, classes, counts, colors,
                 value_labels=[f"{viz.pt(n, 0)} · {viz.pt(100 * n / total, 1)}%" for n in counts])
        ax.set(ylabel="Janelas", title="Janelas por classe")
        ax.set_ylim(top=max(counts) * 1.16)
        fig.tight_layout()
        shares = sorted(100 * n / total for c, n in zip(classes, counts) if c != "NEUTRAL") or [0.0]
        save(fig, "01_classes",
             f"NEUTRAL concentra {viz.pt(100 * per_class['NEUTRAL'] / total, 1)}% das {viz.pt(total, 0)} janelas de "
             f"desenvolvimento; cada gesto tem de {viz.pt(shares[0], 1)}% a {viz.pt(shares[-1], 1)}%. Com esse "
             "desbalanceamento a acurácia engana: a métrica principal é o F1-macro, acompanhado da taxa de falsos "
             "acionamentos em NEUTRAL.")

        # 2. Uma sessão ao longo do tempo
        session = records[0].session_id
        trace = [r for r in records if r.session_id == session]
        seconds = np.array([r.ts_ms / 1000 for r in trace])
        distance = np.array([np.nan if r.distance_cm is None else r.distance_cm for r in trace], dtype=float)
        fig, (ax, strip) = plt.subplots(2, 1, figsize=(6.4, 3.6), sharex=True, height_ratios=[5, 1],
                                        gridspec_kw={"hspace": 0.08})
        ax.plot(seconds, distance, color=viz.AXIS, linewidth=1, zorder=1)
        for name in classes:
            mask = np.array([r.label == name for r in trace])
            ax.scatter(seconds[mask], distance[mask], s=14, color=viz.CLASS_COLORS[name],
                       edgecolor=viz.SURFACE, linewidth=0.5, zorder=3)
        ax.set(ylabel="Distância (cm)", title="Uma sessão: leituras brutas e gesto rotulado")
        no_echo = seconds[np.array([not r.valid_ultrasonic or r.distance_cm is None for r in trace])]
        infrared = seconds[np.array([r.ir_detected for r in trace])]
        strip.scatter(no_echo, np.full(len(no_echo), 1), marker="|", s=70, color=viz.INK, linewidth=1)
        strip.scatter(infrared, np.full(len(infrared), 0), marker="|", s=70, color=viz.INK, linewidth=1)
        strip.set_yticks([0, 1], ["IR ativo", "sem eco"])
        strip.set_ylim(-0.7, 1.7)
        strip.grid(False)
        strip.set_xlabel("Tempo (s)")
        fig.legend(handles=viz.class_handles(), loc="lower center", ncol=4, bbox_to_anchor=(0.5, -0.06),
                   fontsize=8, columnspacing=1.0, handletextpad=0.2)
        fig.subplots_adjust(bottom=0.2)
        save(fig, "02_trace",
             f"Sessão {session}: {len(trace)} leituras em {viz.pt(float(seconds[-1]), 1)} s, com {len(no_echo)} sem eco. "
             "Trechos de repouso, com a mão longe, alternam com episódios curtos de gesto na zona ativa. Os rótulos "
             "seguem o roteiro da coleta; as trocas de gesto são os trechos mais sujeitos a erro de rótulo.")

        # 3. Atributos por classe
        features = np.asarray([w.features for w in windows], dtype=float)
        labels = np.asarray([w.label for w in windows])
        fig, axes = plt.subplots(3, 4, figsize=(6.4, 5.4))
        for ax, (index, feature) in zip(axes.flat, enumerate(FEATURE_NAMES)):
            data = [features[labels == c, index] for c in classes]
            boxes = ax.boxplot(data, patch_artist=True, widths=0.5,
                               medianprops={"color": viz.INK, "linewidth": 1.1},
                               whiskerprops={"color": viz.AXIS}, capprops={"color": viz.AXIS},
                               flierprops={"marker": ".", "markersize": 2, "markerfacecolor": viz.AXIS,
                                           "markeredgecolor": viz.AXIS})
            for box, color in zip(boxes["boxes"], colors):
                box.set(facecolor=color, edgecolor=color)
            ax.set_title(feature, fontsize=8.5)
            ax.set_xticks(range(1, len(classes) + 1), [c[0] for c in classes])
            ax.tick_params(labelsize=7.5)
            if feature.endswith("_ratio"):
                viz.decimal_comma(ax.yaxis, 2)
        legend = axes.flat[-1]
        legend.axis("off")
        legend.legend(handles=viz.class_handles(marker="s"), loc="center", fontsize=7.5, handletextpad=0.2,
                      title="Classe (inicial no eixo)", title_fontsize=7.5)
        fig.tight_layout(h_pad=1.0, w_pad=0.6)
        medians = {c: {f: float(np.median(features[labels == c, i])) for i, f in enumerate(FEATURE_NAMES)}
                   for c in classes if (labels == c).any()}
        gestures = [c for c in classes if c != "NEUTRAL" and c in medians]
        if "NEUTRAL" in medians and gestures:
            level = sorted(medians[c]["d_mean"] for c in gestures)
            text = (f"O nível da distância separa o repouso dos gestos: a mediana de d_mean é "
                    f"{viz.pt(medians['NEUTRAL']['d_mean'], 0)} cm em NEUTRAL e fica entre {viz.pt(level[0], 0)} e "
                    f"{viz.pt(level[-1], 0)} cm nos gestos. ")
        else:
            text = ""
        if "APPROACH" in medians and "RETREAT" in medians:
            text += (f"A direção distingue os gestos entre si: a mediana de d_delta é "
                     f"{viz.pt(medians['APPROACH']['d_delta'], 0)} cm em APPROACH e "
                     f"{viz.pt(medians['RETREAT']['d_delta'], 0)} cm em RETREAT. ")
        save(fig, "03_features", text + "Nenhum atributo separa as quatro classes sozinho; a separação vem da combinação.")

        # 4. Leituras sem eco
        invalid = np.array([not r.valid_ultrasonic or r.distance_cm is None for r in records])
        record_labels = np.array([r.label for r in records])
        sessions = sorted({r.session_id for r in records})
        record_sessions = np.array([r.session_id for r in records])
        by_class = [100 * invalid[record_labels == c].mean() if (record_labels == c).any() else 0.0 for c in classes]
        rates = {s: float(invalid[record_sessions == s].mean()) for s in sessions}
        overall = 100 * float(invalid.mean())
        fig, (left, right) = plt.subplots(1, 2, figsize=(6.4, 2.9), width_ratios=[1.25, 2.4])
        viz.bars(left, [c[0] for c in classes], by_class, colors, value_labels=[f"{viz.pt(v, 1)}%" for v in by_class])
        left.set(ylabel="Leituras sem eco (%)", title="Por classe")
        left.set_ylim(top=max(by_class + [1.0]) * 1.22)
        short = [s.replace("session_", "").replace("sim_", "") for s in sessions]
        viz.bars(right, short, [100 * rates[s] for s in sessions], viz.ACCENT, width=0.4)
        right.axhline(overall, color=viz.INK_SECONDARY, linewidth=0.8)
        right.set(title=f"Por sessão (média {viz.pt(overall, 1)}%)")
        right.tick_params(axis="x", labelrotation=90, labelsize=6.5)
        fig.tight_layout()
        per_session = sorted(100 * v for v in rates.values())
        gesture_rates = sorted(v for c, v in zip(classes, by_class) if c != "NEUTRAL")
        save(fig, "04_invalid",
             f"{viz.pt(overall, 1)}% das leituras não tiveram eco. A taxa é de "
             f"{viz.pt(by_class[classes.index('NEUTRAL')], 1)}% em NEUTRAL e de {viz.pt(gesture_rates[0], 1)}% a "
             f"{viz.pt(gesture_rates[-1], 1)}% nos gestos; entre as sessões vai de {viz.pt(per_session[0], 1)}% a "
             f"{viz.pt(per_session[-1], 1)}%. Como depende da classe, a fração de falhas da janela entra como atributo.")

        # 5. Correlação entre os atributos
        centered = features - features.mean(axis=0)
        norms = np.sqrt((centered ** 2).sum(axis=0))
        denominator = np.outer(norms, norms)
        corr = np.divide(centered.T @ centered, denominator, out=np.zeros_like(denominator), where=denominator > 0)
        size = len(FEATURE_NAMES)
        upper = np.triu(np.ones((size, size), dtype=bool), k=1)
        fig, ax = plt.subplots(figsize=(6.2, 5.2))
        image = ax.imshow(np.ma.masked_where(upper, corr), cmap=viz.diverging_cmap(), vmin=-1, vmax=1)
        for i in range(size):
            for j in range(i + 1):
                ax.text(j, i, viz.pt(corr[i, j], 2), ha="center", va="center", fontsize=6.3,
                        color=viz.SURFACE if abs(corr[i, j]) > 0.6 else viz.INK)
        ax.set_xticks(range(size), FEATURE_NAMES, rotation=45, ha="right", fontsize=7.5)
        ax.set_yticks(range(size), FEATURE_NAMES, fontsize=7.5)
        ax.grid(False)
        ax.spines[["left", "bottom"]].set_visible(False)
        ax.set_title("Correlação de Pearson entre os atributos")
        bar = fig.colorbar(image, ax=ax, shrink=0.75, ticks=[-1, -0.5, 0, 0.5, 1])
        bar.outline.set_visible(False)
        bar.ax.tick_params(labelsize=7.5)
        viz.decimal_comma(bar.ax.yaxis, 1)
        fig.tight_layout()
        pairs = [(abs(corr[i, j]), FEATURE_NAMES[i], FEATURE_NAMES[j]) for i in range(size) for j in range(i)
                 if norms[i] and norms[j]]
        strongest = max(pairs) if pairs else (0.0, "nenhum", "nenhum")
        redundant = sum(1 for value, _, _ in pairs if value >= 0.9)
        save(fig, "05_correlations",
             f"A maior correlação é entre {strongest[1]} e {strongest[2]} ({viz.pt(strongest[0], 2)}), e {redundant} "
             "pares passam de 0,90: os atributos de direção são redundantes entre si. Isso não prejudica árvores nem "
             "modelos regularizados, mas indica espaço para reduzir atributos. Atributos constantes aparecem como zero.")

    text = [f"# EDA do experimento ({cohort})",
            "Somente participantes de desenvolvimento; o teste fica reservado. Dados simulados validam o pipeline, "
            "não o desempenho no hardware."]
    for figure in figures:
        text.extend([f"![{figure['path']}]({Path(figure['path']).with_suffix('.png').name})", figure["interpretation"]])
    (out / "interpretacao.md").write_text("\n\n".join(text) + "\n", encoding="utf-8")
    participants = Counter(w.participant_id for w in windows)
    return {"scope": "development_only", "cohort": cohort, "figures": figures,
            "class_distribution": dict(per_class), "participants": dict(participants),
            "invalid_ratio_by_session": rates}
