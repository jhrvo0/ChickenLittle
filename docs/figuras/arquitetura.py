"""Gera docs/figuras/arquitetura.png (Figura 3 do relatorio de Sistemas Embarcados).

Uso, na raiz do repositorio: python docs/figuras/arquitetura.py

Mostra os dois caminhos da placa fisica (USB e Wi-Fi/MQTT ate o broker da rede
local e o SQLite isolado) e, separada, a stack Docker de demonstracao, em que um
dispositivo simulado publica no broker local, a ingestao grava em PostgreSQL e a
API entrega as leituras ao nivel Operacao do dashboard.
"""
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch  # noqa: E402

OUT = Path(__file__).with_name("arquitetura.png")
INK, SOFT, PANEL, EDGE = "#111111", "#444444", "#f1f1f1", "#bbbbbb"


def panel(ax, x, y, w, h, title, dashed=False):
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0,rounding_size=1.2",
                                fc=PANEL if not dashed else "white", ec=EDGE, lw=1.2,
                                ls="--" if dashed else "-"))
    ax.text(x + 1.5, y + h - 2.2, title, fontsize=9, fontweight="bold", color="#555555", va="center")


def box(ax, x, y, w, h, title, sub):
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0,rounding_size=1.0",
                                fc="white", ec="#333333", lw=1.4))
    ax.text(x + w / 2, y + h * 0.64, title, fontsize=10, fontweight="bold", color=INK, ha="center", va="center")
    ax.text(x + w / 2, y + h * 0.28, sub, fontsize=8, color=SOFT, ha="center", va="center")


def arrow(ax, a, b, label=None, dashed=False, lxy=None, rad=0.0):
    ax.add_patch(FancyArrowPatch(a, b, arrowstyle="-|>", mutation_scale=11, lw=1.4, color="#222222",
                                 ls="--" if dashed else "-", connectionstyle=f"arc3,rad={rad}"))
    if label:
        x, y = lxy if lxy else ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
        ax.text(x, y, label, fontsize=7.5, color=SOFT, ha="center", va="center",
                bbox=dict(fc="white", ec="none", pad=0.6))


def main():
    fig, ax = plt.subplots(figsize=(10, 6.4), dpi=200)
    ax.set_xlim(0, 100)
    ax.set_ylim(0, 64)
    ax.axis("off")

    # Placa fisica
    panel(ax, 1, 50, 98, 13, "DISPOSITIVO (placa física)")
    box(ax, 3, 51.5, 19, 8, "Sensores", "HC-SR04 · TCRT5000")
    box(ax, 28, 51.5, 30, 8, "ESP32 (FreeRTOS)", "aquisição 70 ms · TinyML (MLP)")
    box(ax, 66, 51.5, 31, 8, "Fila estática (32)", "tarefa de rede no núcleo 0 · QoS 1")
    arrow(ax, (22, 55.5), (28, 55.5))
    arrow(ax, (58, 55.5), (66, 55.5))

    panel(ax, 1, 35, 98, 13, "TRANSPORTE")
    box(ax, 3, 36.5, 30, 8, "USB serial", "JSON Lines v1 (115200)")
    box(ax, 58, 36.5, 39, 8, "Wi-Fi 2,4 GHz + Mosquitto", "rede local · MQTT 3.1.1 · TLS · ACL")
    arrow(ax, (36, 51.5), (24, 44.5), "sensor_frame", lxy=(30, 48.2))
    arrow(ax, (81.5, 51.5), (81.5, 44.5), "samples", lxy=(81.5, 48.2))

    panel(ax, 1, 20, 98, 13, "NOTEBOOK (bancada)")
    box(ax, 3, 21.5, 30, 8, "Sessão + MotionEngine", "regras · ML · TinyML · portão")
    box(ax, 38, 21.5, 34, 8, "Dashboard MotionLab", "Control · Canvas · Music · Slides · Intelligence")
    box(ax, 77, 21.5, 20, 8, "Consumidor", "SQLite isolado")
    arrow(ax, (27, 36.5), (27, 29.5))
    arrow(ax, (33, 25.5), (38, 25.5), "/api/live", lxy=(35.5, 31))
    arrow(ax, (87, 36.5), (87, 29.5))

    # Stack Docker de demonstracao
    panel(ax, 1, 1, 98, 17, "STACK DOCKER DE DEMONSTRAÇÃO (docker compose up --build)", dashed=True)
    box(ax, 3, 3, 17, 8.5, "Dispositivo", "simulado · 70 ms")
    box(ax, 23, 3, 17, 8.5, "Mosquitto local", "127.0.0.1:1883")
    box(ax, 43, 3, 17, 8.5, "PostgreSQL", "leituras · sessões")
    box(ax, 63, 3, 34, 8.5, "Airflow · MLflow · API", "DAG a cada 15 min · inferência")
    arrow(ax, (20, 7.25), (23, 7.25))
    arrow(ax, (40, 7.25), (43, 7.25))
    arrow(ax, (60, 7.25), (63, 7.25))
    arrow(ax, (80, 11.5), (64, 21.5), "/api/ml/* · nível Operação", dashed=True, lxy=(72, 16.5))

    fig.savefig(OUT, bbox_inches="tight", facecolor="white")
    print(f"gravado: {OUT.name}")


if __name__ == "__main__":
    main()
