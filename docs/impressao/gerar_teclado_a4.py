"""Gera o teclado de papel do Air Music · Piano em PDF A4 (paisagem), com medidas exatas.

Só biblioteca padrão: o PDF é escrito à mão (vetores + Helvetica), então cada tecla tem
exatamente a largura pedida quando impressa em tamanho real (100%).

Uso (padrão igual ao do dashboard: 1ª tecla a 5 cm, teclas de 3 cm, 8 teclas):
    python docs/impressao/gerar_teclado_a4.py
    python docs/impressao/gerar_teclado_a4.py --inicio 6 --largura 3 --teclas 9 --saida meu_teclado.pdf
"""
from __future__ import annotations

import argparse
from pathlib import Path

MM = 72 / 25.4                      # pontos PDF por milímetro
PAGE_W, PAGE_H = 297 * MM, 210 * MM  # A4 paisagem
SOLFEGE = ["Dó", "Ré", "Mi", "Fá", "Sol", "Lá", "Si"]
# Mesmas cores do Motion Canvas (Dó vermelho … Si violeta), clareadas para impressão.
NOTE_RGB = [(232, 96, 88), (236, 150, 80), (236, 205, 110), (143, 207, 120), (110, 200, 200), (110, 150, 232), (170, 130, 236)]


def pastel(rgb: tuple[int, int, int], mix: float = 0.45) -> tuple[float, float, float]:
    return tuple((c + (255 - c) * mix) / 255 for c in rgb)


def label(i: int) -> str:
    return SOLFEGE[i % 7] + "’" * (i // 7)


def fmt_cm(v: float) -> str:
    return f"{v:.1f}".rstrip("0").rstrip(".").replace(".", ",")


def pdf_text(s: str) -> str:
    raw = s.encode("cp1252")
    return "(" + "".join(chr(b) if 32 <= b < 127 and chr(b) not in "()\\" else f"\\{b:03o}" for b in raw) + ")"


# Larguras da Helvetica-Bold / Helvetica (1/1000 em) para centralizar o texto.
def text_width(s: str, size: float, bold: bool) -> float:
    w_bold = {"D": 722, "ó": 611, "R": 722, "é": 556, "M": 833, "i": 278, "F": 611, "á": 556, "S": 667, "o": 611, "l": 278,
              "L": 611, "’": 278, " ": 278}
    avg = 600 if bold else 540
    return sum((w_bold.get(ch, avg) if bold else avg) for ch in s) * size / 1000


class Canvas:
    def __init__(self) -> None:
        self.ops: list[str] = []

    def rect(self, x, y, w, h, fill=None, stroke=None, lw=0.6) -> None:
        if fill:
            self.ops.append(f"{fill[0]:.3f} {fill[1]:.3f} {fill[2]:.3f} rg")
        if stroke:
            self.ops.append(f"{stroke[0]:.3f} {stroke[1]:.3f} {stroke[2]:.3f} RG {lw:.2f} w")
        op = "B" if fill and stroke else "f" if fill else "S"
        self.ops.append(f"{x * MM:.2f} {y * MM:.2f} {w * MM:.2f} {h * MM:.2f} re {op}")

    def line(self, x1, y1, x2, y2, lw=0.6, gray=0.0) -> None:
        self.ops.append(f"{gray:.2f} G {lw:.2f} w {x1 * MM:.2f} {y1 * MM:.2f} m {x2 * MM:.2f} {y2 * MM:.2f} l S")

    def text(self, x, y, s, size, bold=False, align="left", gray=0.0) -> None:
        w = text_width(s, size, bold) / MM
        if align == "center":
            x -= w / 2
        elif align == "right":
            x -= w
        font = "F2" if bold else "F1"
        self.ops.append(f"BT /{font} {size:.1f} Tf {gray:.2f} g {x * MM:.2f} {y * MM:.2f} Td {pdf_text(s)} Tj ET")


def build(start_cm: float, key_cm: float, keys: int) -> bytes:
    span = keys * key_cm * 10  # mm
    if span > 270:
        raise SystemExit(f"{keys} teclas de {fmt_cm(key_cm)} cm ({span / 10:.1f} cm) não cabem numa A4 deitada (máx. 27 cm).")
    c = Canvas()
    x0 = (297 - span) / 2            # borda da 1ª tecla (distância start_cm do sensor)
    y0, h = 62, 105                  # base e altura das teclas (mm)
    kw = key_cm * 10
    c.text(148.5, 192, "MotionLab · Air Music Piano", 16, bold=True, align="center")
    c.text(148.5, 184, f"Teclas de {fmt_cm(key_cm)} cm · 1ª tecla a {fmt_cm(start_cm)} cm do sensor · imprima em TAMANHO REAL (100%)",
           9, align="center", gray=0.35)
    for i in range(keys):
        x = x0 + i * kw
        c.rect(x, y0, kw, h, fill=pastel(NOTE_RGB[i % 7]), stroke=(0, 0, 0), lw=1.0)
        size = min(30, kw * 2.0)
        c.text(x + kw / 2, y0 + h / 2 - size / MM / 3, label(i), size, bold=True, align="center")
    # Régua: marca por centímetro, maior nas bordas das teclas, com a distância ao sensor.
    total_cm = keys * key_cm
    n_cm = int(round(total_cm * 10))
    for mm in range(0, n_cm + 1):
        x = x0 + mm
        border = abs((mm / 10) / key_cm - round((mm / 10) / key_cm)) < 1e-6
        if border:
            c.line(x, y0, x, y0 - 6, lw=1.0)
            c.text(x, y0 - 12, fmt_cm(start_cm + mm / 10), 11, bold=True, align="center")
        elif mm % 10 == 0:
            c.line(x, y0, x, y0 - 3.5, lw=0.6, gray=0.2)
        elif mm % 5 == 0:
            c.line(x, y0, x, y0 - 2, lw=0.4, gray=0.45)
    c.line(x0, y0, x0 + span, y0, lw=1.0)
    c.text(x0 - 2, y0 - 6, "« SENSOR", 8, bold=True, align="right")
    c.text(x0 - 2, y0 - 10, f"a {fmt_cm(start_cm)} cm", 8, align="right", gray=0.3)
    # Barra de conferência: exatamente 10 cm.
    bx, by = 297 - 15 - 100, 20
    c.line(bx, by, bx + 100, by, lw=1.4)
    for x in (bx, bx + 100):
        c.line(x, by - 2.5, x, by + 2.5, lw=1.4)
    for k in range(1, 10):
        c.line(bx + 10 * k, by, bx + 10 * k, by + 1.5, lw=0.5, gray=0.3)
    c.text(bx + 50, by - 7, "10 cm exatos: confira com uma régua após imprimir", 8.5, align="center", gray=0.25)
    c.text(15, 20, f"Faixa das teclas: {fmt_cm(total_cm)} cm (de {fmt_cm(start_cm)} a {fmt_cm(start_cm + total_cm)} cm).", 8.5, gray=0.25)
    c.text(15, 15, "No Air Music: ponha a mão no meio do Dó e clique em \"Calibrar: mão no centro do Dó\".", 8.5, gray=0.25)

    stream = "\n".join(c.ops).encode("latin-1")
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {PAGE_W:.2f} {PAGE_H:.2f}] "
         "/Resources << /Font << /F1 5 0 R /F2 6 0 R >> >> /Contents 4 0 R >>").encode(),
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>",
    ]
    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for n, body in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{n} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{o:010d} 00000 n \n".encode() for o in offsets)
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return bytes(out)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--inicio", type=float, default=5.0, help="distância da 1ª tecla ao sensor (cm)")
    ap.add_argument("--largura", type=float, default=3.0, help="largura de cada tecla (cm)")
    ap.add_argument("--teclas", type=int, default=8, help="número de teclas")
    ap.add_argument("--saida", type=Path, default=Path(__file__).with_name("teclado_piano_a4.pdf"))
    a = ap.parse_args()
    a.saida.write_bytes(build(a.inicio, a.largura, a.teclas))
    print(f"PDF gerado: {a.saida}")


if __name__ == "__main__":
    main()
