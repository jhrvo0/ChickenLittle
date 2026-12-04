"""Estilo único dos gráficos do MotionLab: notebooks, EDA do experimento e figuras do relatório.

A cor é escolhida pela função que cumpre:

- identidade: cada gesto tem uma cor fixa em todos os gráficos. São três matizes (azul, laranja e
  água-marinha); o repouso, classe de contexto, fica em cinza. Três matizes é o máximo que
  mantém separação segura para daltonismo quando quaisquer dois grupos podem ficar lado a lado
  (dispersão e pequenos múltiplos);
- ordem ou magnitude: um matiz só, do claro ao escuro;
- polaridade (correlação): azul e vermelho, com cinza neutro no zero.

Laranja e água-marinha têm contraste menor que 3:1 sobre branco. Por isso todo gráfico leva
rótulos visíveis, legenda ou a tabela dos valores ao lado.
"""
from __future__ import annotations

INK = "#191919"            # texto principal
INK_SECONDARY = "#666666"  # eixos, legendas
GRID = "#e7e7e7"
AXIS = "#c2c2c2"
SURFACE = "#ffffff"
ACCENT = "#257de0"         # série única
CONTEXT = "#9c9c9c"        # contexto, sem ênfase

CLASS_COLORS = {"NEUTRAL": CONTEXT, "APPROACH": "#257de0", "RETREAT": "#f47230", "HOLD": "#00b894"}
CLASS_LABELS = {"NEUTRAL": "NEUTRAL · repouso", "APPROACH": "APPROACH · aproximar",
                "RETREAT": "RETREAT · afastar", "HOLD": "HOLD · segurar"}
ORDINAL_5 = ["#84b9f3", "#519ced", "#257de0", "#1b64be", "#0e3d7e"]  # cinco níveis ordenados
SEQUENTIAL = ["#cce3fd", "#9dc8f7", "#6aabf1", "#338ced", "#2370cd", "#1757ac", "#0e3d7e"]
DIVERGING = ["#257de0", "#efefef", "#ec4647"]  # negativo, zero, positivo


def apply_style(dpi=110):
    """Aplica o estilo aos gráficos seguintes: marcas finas, grade discreta e texto em tons de cinza."""
    import matplotlib as mpl

    mpl.rcParams.update({
        "figure.dpi": dpi, "savefig.dpi": 200, "savefig.bbox": "tight",
        "figure.facecolor": SURFACE, "axes.facecolor": SURFACE, "savefig.facecolor": SURFACE,
        "font.family": "sans-serif", "font.sans-serif": ["Segoe UI", "Helvetica Neue", "Arial", "DejaVu Sans"],
        "font.size": 10, "text.color": INK,
        "axes.titlesize": 11, "axes.titleweight": "semibold", "axes.titlelocation": "left", "axes.titlecolor": INK,
        "axes.labelsize": 10, "axes.labelcolor": INK_SECONDARY,
        "axes.edgecolor": AXIS, "axes.linewidth": 0.8, "axes.spines.top": False, "axes.spines.right": False,
        "axes.grid": True, "axes.grid.axis": "y", "axes.axisbelow": True,
        "grid.color": GRID, "grid.linewidth": 0.8, "grid.linestyle": "-",
        "xtick.color": INK_SECONDARY, "ytick.color": INK_SECONDARY, "xtick.labelsize": 9, "ytick.labelsize": 9,
        "xtick.major.size": 0, "ytick.major.size": 0,
        "lines.linewidth": 2.0, "lines.solid_capstyle": "round", "lines.solid_joinstyle": "round",
        "legend.frameon": False, "legend.fontsize": 9,
    })


def pt(value, decimals=2):
    """Número no formato brasileiro (vírgula decimal, ponto de milhar)."""
    text = f"{value:,.{decimals}f}"
    return text.replace(",", " ").replace(".", ",").replace(" ", ".")


def decimal_comma(axis, decimals=1):
    """Marcas do eixo com vírgula decimal."""
    from matplotlib.ticker import FuncFormatter

    axis.set_major_formatter(FuncFormatter(lambda value, _pos: pt(value, decimals)))


def bars(ax, labels, values, colors=ACCENT, *, width=0.5, value_labels=None, horizontal=False):
    """Barras finas a partir de uma única base, com a ponta arredondada e, se pedido, o valor na ponta.

    `value_labels` é a lista de textos das pontas (None para não rotular). O contorno da mesma cor
    com junção arredondada cria a ponta curva; o trecho sob a base é cortado pelo próprio eixo.
    """
    positions = list(range(len(values)))
    palette = [colors] * len(values) if isinstance(colors, str) else list(colors)
    draw = ax.barh if horizontal else ax.bar
    drawn = draw(positions, values, width, color=palette, edgecolor=palette, linewidth=4.0, joinstyle="round", zorder=3)
    if horizontal:
        ax.set_yticks(positions, labels)
        ax.set_xlim(left=0)
        ax.invert_yaxis()
        ax.grid(axis="x")
        ax.grid(axis="y", visible=False)
    else:
        ax.set_xticks(positions, labels)
        ax.set_ylim(bottom=0)
    if value_labels is not None:
        for position, value, text in zip(positions, values, value_labels):
            if horizontal:
                ax.annotate(text, (value, position), xytext=(7, 0), textcoords="offset points",
                            ha="left", va="center", fontsize=9, color=INK)
            else:
                ax.annotate(text, (position, value), xytext=(0, 6), textcoords="offset points",
                            ha="center", va="bottom", fontsize=9, color=INK)
    return drawn


def class_handles(classes=None, *, marker="o"):
    """Itens de legenda dos gestos, na ordem canônica."""
    from matplotlib.lines import Line2D

    names = classes or list(CLASS_COLORS)
    return [Line2D([], [], marker=marker, linestyle="", markersize=8, markerfacecolor=CLASS_COLORS[name],
                   markeredgecolor=SURFACE, label=CLASS_LABELS[name]) for name in names]


def diverging_cmap():
    """Mapa de cores para valores com sinal: azul (negativo), cinza neutro (zero), vermelho (positivo)."""
    from matplotlib.colors import LinearSegmentedColormap

    return LinearSegmentedColormap.from_list("motionlab_divergente", DIVERGING)


def sequential_cmap():
    """Mapa de cores de um matiz para magnitude: mais escuro significa mais."""
    from matplotlib.colors import LinearSegmentedColormap

    return LinearSegmentedColormap.from_list("motionlab_sequencial", SEQUENTIAL)
