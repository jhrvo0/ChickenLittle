"""Monta o relatório no formato SBC (.docx e, se possível, .pdf) a partir do texto em Markdown.

Uso: python -m ml.report_document [--pdf]

O texto do relatório fica em `reports/relatorio_aprendizado_maquina.md`. Este script abre o template
da SBC (`docs/academico/sbc_template.docx`), retira o conteúdo de exemplo e escreve o relatório com a
mesma formatação que o template aplica a cada elemento:

- página A4, uma coluna, margens de 3,5 cm (superior), 2,5 cm (inferior) e 3,0 cm (laterais), sem
  cabeçalho, rodapé ou número de página: vêm do próprio template e não são tocadas;
- texto em Times 12, justificado, com 6 pt antes de cada parágrafo; o primeiro parágrafo de cada
  seção sem recuo e os seguintes com recuo de 1,27 cm (uma tabulação, como no template);
- título em 16 pt negrito; autores em 12 pt negrito; endereço em 12 pt; e-mails em Courier New 10;
- abstract e resumo em itálico, com recuo de 0,8 cm dos dois lados;
- títulos de seção em 13 pt negrito e de subseção em 12 pt negrito, alinhados à esquerda;
- legendas em Helvetica 10 negrito, centralizadas quando cabem em uma linha e justificadas quando
  não cabem, com recuo de 0,8 cm; tabelas sem fundo colorido, só com as linhas necessárias;
- referências em 12 pt, com recuo de 0,5 cm a partir da segunda linha.

Markdown aceito: `# título`, parágrafos, `**negrito**`, `*itálico*`, uma linha só com `` `texto` ``
para os e-mails, `## seção`, `### subseção`, `![descrição](figura.png)` seguido de `**Figura N. ...**`,
`**Tabela N. ...**` seguido de uma tabela com `|` (`<br>` quebra a linha dentro de uma célula), e itens
`- ...` na seção de referências.

Com `--pdf`, exporta o PDF pelo Microsoft Word (Windows) ou pelo LibreOffice. O PDF precisa ser
gerado em uma máquina com a fonte Times New Roman instalada.

Depende de `python-docx` (ver `requirements-notebook.txt`).
"""
from __future__ import annotations

import argparse
from pathlib import Path
import re
import shutil
import subprocess
import sys
import unicodedata

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "reports/relatorio_aprendizado_maquina.md"
TEMPLATE = ROOT / "docs/academico/sbc_template.docx"
TEXT_WIDTH_CM = 15.0                                  # A4 menos as margens laterais de 3,0 cm
FIGURE_WIDTH_CM = {"01_classes.png": 11.5, "03_features.png": 13.5, "04_invalid.png": 12.5, "05_correlations.png": 12.0,
                   "painel_operacao.png": 15.0, "painel_operacao_relatorio.png": 14.5}
DEFAULT_FIGURE_WIDTH_CM = 14.5
CAPTION_INDENT_CM = 0.8                               # recuo das legendas, dos dois lados
CAPTION_FONT_PT = 10
TABLE_FONT_PT = 10
CELL_PADDING_CM = 0.13                                # folga à esquerda e à direita do texto de cada célula
LINE_BREAK = "<br>"                                   # quebra de linha dentro de uma célula de tabela
INLINE = re.compile(r"(\*\*.+?\*\*|\*.+?\*|`.+?`)")
# Largura dos caracteres em milésimos do tamanho da fonte (o que não está na tabela usa o valor de `None`).
# A Times dimensiona as colunas das tabelas; a Helvetica em negrito diz se uma legenda cabe em uma linha.
_TIMES_UNITS = {250: " .,·'", 278: "ijlt:;/!|", 333: "fr()-I[]", 389: "sJ", 444: "acez?", 556: "FPS", 564: "+=×−<>±", 611: "ELTZ",
                667: "BCR", 722: "ADGHKNOQUVXYw&", 778: "m", 833: "%", 889: "M", 944: "W", 1000: "—", None: 500}
_HELVETICA_BOLD_UNITS = {278: " .,·'ijlI!|/", 333: "ft()-[]:;", 389: "r", 500: "z", 556: "0123456789aceksvxyJ_–", 584: "+=×−<>±",
                         667: "EPSVXY", 722: "ABCDHKNRU&", 778: "GOQw", 833: "M", 889: "m%", 944: "W", 1000: "—", None: 611}


def parse_inline(text):
    """Texto com `**negrito**`, `*itálico*` e `` `código` `` → lista de (trecho, negrito, itálico, código)."""
    runs = []
    for piece in INLINE.split(text):
        if not piece:
            continue
        if piece.startswith("**") and piece.endswith("**") and len(piece) > 4:
            runs.append((piece[2:-2], True, False, False))
        elif piece.startswith("`") and piece.endswith("`") and len(piece) > 2:
            runs.append((piece[1:-1], False, False, True))
        elif piece.startswith("*") and piece.endswith("*") and len(piece) > 2:
            runs.append((piece[1:-1], False, True, False))
        else:
            runs.append((piece, False, False, False))
    return runs


def plain(text):
    return "".join(piece for piece, *_ in parse_inline(text))


def parse_table(lines):
    """Tabela em Markdown → (cabeçalho, alinhamentos, linhas). Alinhamento vem da linha `|:---|---:|`."""
    cells = [[c.strip() for c in line.strip().strip("|").split("|")] for line in lines]
    header, marks, rows = cells[0], cells[1], cells[2:]
    align = ["center" if m.startswith(":") and m.endswith(":") else "right" if m.endswith(":") else "left" for m in marks]
    if any(len(row) != len(header) for row in rows) or len(align) != len(header):
        raise ValueError(f"Tabela com número de colunas irregular: {header}")
    return header, align, rows


def parse_markdown(text):
    """Divide o Markdown do relatório em blocos: título, cabeçalho, seções, parágrafos, figuras, tabelas e referências."""
    chunks = [c.strip("\n") for c in re.split(r"\n\s*\n", text.replace("\r\n", "\n")) if c.strip()]
    blocks, in_body, in_references, index = [], False, False, 0
    while index < len(chunks):
        chunk = chunks[index]
        first = chunk.splitlines()[0]
        if first.startswith("# "):
            blocks.append({"kind": "title", "text": first[2:].strip()})
        elif first.startswith("### "):
            blocks.append({"kind": "subsection", "text": first[4:].strip()})
        elif first.startswith("## "):
            in_body, in_references = True, first[3:].strip().lower().startswith("refer")
            blocks.append({"kind": "section", "text": first[3:].strip()})
        elif not in_body:
            joined = " ".join(chunk.splitlines())
            if joined.startswith("**Abstract.**") or joined.startswith("**Resumo.**"):
                label, _, body = joined.partition(".**")
                blocks.append({"kind": "abstract", "label": label[2:] + ".", "text": body.strip()})
            elif joined.startswith("`") and joined.endswith("`"):
                blocks.append({"kind": "email", "text": joined.strip("`")})
            else:
                kind = "authors" if not any(b["kind"] == "authors" for b in blocks) else "address"
                blocks.append({"kind": kind, "text": joined})
        elif in_references:
            for line in chunk.splitlines():
                if line.startswith("- "):
                    blocks.append({"kind": "reference", "text": line[2:].strip()})
        elif first.startswith("!["):
            match = re.match(r"!\[(.*?)\]\((.+?)\)", first)
            if not match or index + 1 >= len(chunks) or not chunks[index + 1].startswith("**Figura"):
                raise ValueError(f"Figura sem legenda `**Figura N. ...**` logo abaixo: {first}")
            index += 1
            blocks.append({"kind": "figure", "alt": match.group(1), "path": match.group(2),
                           "caption": plain(" ".join(chunks[index].splitlines()))})
        elif first.startswith("**Tabela") and index + 1 < len(chunks) and chunks[index + 1].lstrip().startswith("|"):
            header, align, rows = parse_table(chunks[index + 1].splitlines())
            blocks.append({"kind": "table", "caption": plain(" ".join(chunk.splitlines())), "header": header, "align": align, "rows": rows})
            index += 1
        else:
            blocks.append({"kind": "paragraph", "text": " ".join(chunk.splitlines())})
        index += 1
    return blocks


def _width_cm(text, size, units):
    widths = {char: value for value, chars in units.items() if value for char in chars}
    return sum(widths.get(unicodedata.normalize("NFD", char)[0], units[None]) for char in text) / 1000 * size * 2.54 / 72


def text_width_cm(text, size=TABLE_FONT_PT, bold=False):
    """Largura aproximada de um texto em Times, em cm, pelas métricas da fonte."""
    return _width_cm(text, size, _TIMES_UNITS) * (1.08 if bold else 1.0)


def caption_fits_one_line(text):
    """Diz se a legenda (Helvetica 10 negrito, com os recuos) cabe em uma linha; deixa 3% de folga."""
    return _width_cm(text, CAPTION_FONT_PT, _HELVETICA_BOLD_UNITS) <= (TEXT_WIDTH_CM - 2 * CAPTION_INDENT_CM) * 0.97


def column_widths(header, rows):
    """Larguras das colunas em cm: cada uma com a largura do seu texto mais largo.

    Se a soma passar da largura do texto da página, só as colunas mais largas cedem espaço (o texto
    delas quebra de linha), nunca abaixo da largura da maior palavra.
    """
    def widest(value, bold, pieces):
        return max(text_width_cm(piece, bold=bold) for piece in pieces(plain(value))) + 2 * CELL_PADDING_CM + 0.1

    def measure(pieces):
        return [max(widest(header[i], True, pieces), *(widest(row[i], False, pieces) for row in rows)) for i in range(len(header))]

    widths = measure(lambda text: text.split(LINE_BREAK))
    minimum = measure(lambda text: text.replace(LINE_BREAK, " ").split() or [""])
    while sum(widths) > TEXT_WIDTH_CM + 1e-6:
        top = max(widths)
        level = [i for i, w in enumerate(widths) if w > top - 1e-6]
        below = max((w for w in widths if w <= top - 1e-6), default=0.0)
        cut = min(top - below, (sum(widths) - TEXT_WIDTH_CM) / len(level))
        for i in level:
            widths[i] = top - cut
    if any(w < m - 1e-6 for w, m in zip(widths, minimum)):
        raise ValueError(f"Tabela larga demais para a página: {header}")
    return widths


def build_document(blocks, template, figures_root):
    """Escreve os blocos em um documento aberto a partir do template da SBC."""
    from docx import Document
    from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT, WD_TABLE_ALIGNMENT
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Cm, Pt

    document = Document(str(template))
    body = document.element.body
    for child in list(body):                          # sai o texto de exemplo; ficam página, margens e estilos
        if child.tag != qn("w:sectPr"):
            body.remove(child)
    for rel_id, rel in list(document.part.rels.items()):
        if rel.reltype.endswith("/image"):
            document.part.drop_rel(rel_id)            # imagens de exemplo do template
    for language in document.styles.element.iter(qn("w:lang")):
        language.set(qn("w:val"), "pt-BR")           # o template vem marcado como inglês; o texto é português
    properties = document.core_properties          # o que o Word e o leitor de PDF mostram como título e autor
    properties.title = next((plain(b["text"]) for b in blocks if b["kind"] == "title"), "")
    properties.author = properties.last_modified_by = next((plain(b["text"]) for b in blocks if b["kind"] == "authors"), "")
    properties.language = "pt-BR"
    alignments = {"left": WD_ALIGN_PARAGRAPH.LEFT, "center": WD_ALIGN_PARAGRAPH.CENTER,
                  "right": WD_ALIGN_PARAGRAPH.RIGHT, "justify": WD_ALIGN_PARAGRAPH.JUSTIFY}

    def style_run(run, *, font=None, size=None, bold=False, italic=False, proof=None):
        if font:
            fonts = run._element.get_or_add_rPr().get_or_add_rFonts()
            for attribute in ("w:ascii", "w:hAnsi", "w:cs", "w:eastAsia"):
                fonts.set(qn(attribute), font)
        if size:
            run.font.size = Pt(size)
        if bold:
            run.font.bold = True
        if italic:
            run.font.italic = True
        if proof is False:                             # e-mails e referências: o revisor ortográfico do Word ignora
            run.font.no_proof = True
        elif proof:                                    # trecho em outro idioma (o abstract)
            language = OxmlElement("w:lang")
            language.set(qn("w:val"), proof)
            run._element.get_or_add_rPr().append(language)
        return run

    def layout(paragraph, *, align=None, before=None, after=None, left=None, right=None, first=None, keep=False):
        fmt = paragraph.paragraph_format
        fmt.alignment = alignments[align] if align else None
        fmt.line_spacing = 1.0
        if before is not None:
            fmt.space_before = Pt(before)
        if after is not None:
            fmt.space_after = Pt(after)
        if left is not None:
            fmt.left_indent = Cm(left)
        if right is not None:
            fmt.right_indent = Cm(right)
        if first is not None:
            fmt.first_line_indent = Cm(first)
        if keep:
            fmt.keep_with_next = True
        return paragraph

    def write(paragraph, text, *, font=None, size=None, bold=False, italic=False, proof=None):
        for piece, piece_bold, piece_italic, _code in parse_inline(text):
            style_run(paragraph.add_run(piece), font=font, size=size, bold=bold or piece_bold, italic=italic or piece_italic, proof=proof)
        return paragraph

    def caption(text, *, keep=False):
        paragraph = layout(document.add_paragraph(), align="center" if caption_fits_one_line(text) else "justify",
                           before=6, after=6, left=CAPTION_INDENT_CM, right=CAPTION_INDENT_CM, first=0, keep=keep)
        style_run(paragraph.add_run(text), font="Helvetica Neue", size=CAPTION_FONT_PT, bold=True)

    def borders(cell, **edges):
        properties = cell._element.get_or_add_tcPr()
        box = properties.find(qn("w:tcBorders"))
        if box is None:
            box = OxmlElement("w:tcBorders")
            properties.append(box)
        for edge, size in edges.items():
            line = OxmlElement(f"w:{edge}")
            line.set(qn("w:val"), "single")
            line.set(qn("w:sz"), str(size))
            line.set(qn("w:space"), "0")
            line.set(qn("w:color"), "000000")
            box.append(line)

    first_in_section = True
    for block in blocks:
        kind = block["kind"]
        if kind == "title":
            write(layout(document.add_paragraph(), align="center", before=12, after=0, left=0, right=0, first=0), block["text"], font="Times", size=16, bold=True)
        elif kind == "authors":
            write(layout(document.add_paragraph(), align="center", before=12, after=0, left=0, right=0, first=0), block["text"], font="Times", size=12, bold=True)
        elif kind == "address":
            write(layout(document.add_paragraph(), align="center", before=12, after=0, left=0, right=0, first=0), block["text"], font="Times", size=12)
        elif kind == "email":
            write(layout(document.add_paragraph(), align="center", before=6, after=6, left=0, right=0, first=0), block["text"],
                  font="Courier New", size=10, proof=False)
        elif kind == "abstract":
            paragraph = layout(document.add_paragraph(), align="justify", before=6, after=6, left=0.8, right=0.8, first=0)
            proof = "en-US" if block["label"].startswith("Abstract") else None
            style_run(paragraph.add_run(block["label"] + " "), font="Times", size=12, bold=True, italic=True, proof=proof)
            write(paragraph, block["text"], font="Times", size=12, italic=True, proof=proof)
        elif kind in ("section", "subsection"):
            write(layout(document.add_paragraph(), align="left", before=12, after=0, left=0, right=0, first=0, keep=True),
                  block["text"], font="Times", size=13 if kind == "section" else 12, bold=True)
            first_in_section = True
        elif kind == "paragraph":
            paragraph = document.add_paragraph()      # sem formatação direta: Times 12, justificado, 6 pt antes (padrão do template)
            if not first_in_section:
                paragraph.add_run().add_tab()         # recuo de 1,27 cm, como nos parágrafos do template
            write(paragraph, block["text"])
            first_in_section = False
        elif kind == "figure":
            image = figures_root / block["path"]
            if not image.is_file():
                raise FileNotFoundError(f"Figura não encontrada: {image}")
            paragraph = layout(document.add_paragraph(), align="center", before=6, after=0, left=0, right=0, first=0, keep=True)
            paragraph.add_run().add_picture(str(image), width=Cm(FIGURE_WIDTH_CM.get(image.name, DEFAULT_FIGURE_WIDTH_CM)))
            caption(block["caption"])
            first_in_section = False
        elif kind == "table":
            caption(block["caption"], keep=True)
            header, rows, widths = block["header"], block["rows"], column_widths(block["header"], block["rows"])
            table = document.add_table(rows=len(rows) + 1, cols=len(header))
            table.alignment = WD_TABLE_ALIGNMENT.CENTER
            table.autofit = False
            margins = OxmlElement("w:tblCellMar")     # o estilo de tabela do template deixa 5 pt em volta de cada célula
            for edge, space in (("top", 0), ("left", CELL_PADDING_CM), ("bottom", 0), ("right", CELL_PADDING_CM)):
                side = OxmlElement(f"w:{edge}")
                side.set(qn("w:w"), str(round(space / 2.54 * 1440)))
                side.set(qn("w:type"), "dxa")
                margins.append(side)
            table._tbl.tblPr.append(margins)
            for column, width in enumerate(widths):
                table.columns[column].width = Cm(width)
            for row_index, values in enumerate([header, *rows]):
                row = table.rows[row_index]
                row._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
                for column, value in enumerate(values):
                    cell = row.cells[column]
                    cell.width = Cm(widths[column])
                    paragraph = layout(cell.paragraphs[0], align=block["align"][column], before=2.5, after=2.5, left=0, right=0, first=0,
                                       keep=row_index < len(rows))
                    for line_index, line in enumerate(value.split(LINE_BREAK)):
                        if line_index:
                            style_run(paragraph.add_run(), font="Times", size=TABLE_FONT_PT).add_break()
                        write(paragraph, line.strip(), font="Times", size=TABLE_FONT_PT, bold=row_index == 0)
                    if row_index == 0:
                        cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.BOTTOM
                        borders(cell, top=8, bottom=4)
                    if row_index == len(rows):
                        borders(cell, bottom=8)
            first_in_section = False
        elif kind == "reference":
            # Um endereço não quebra de linha: justificado, ele esticaria os espaços da linha anterior.
            write(layout(document.add_paragraph(), align="left" if "http" in block["text"] else "justify", before=6, after=0,
                         left=0.5, right=0, first=-0.5), block["text"], font="Times", size=12, proof=False)
    return document


MACOS_FONT_DIRS = ("/System/Library/Fonts", "/System/Library/Fonts/Supplemental", "/Library/Fonts", "~/Library/Fonts")


def _libreoffice_env():
    """Ambiente do LibreOffice: no macOS, o modo headless procura fontes pelo fontconfig embutido, que
    não enxerga as pastas do sistema e troca Times e Courier New por fontes substitutas (o PDF sai com
    outra fonte e outra paginação). Um fonts.conf temporário aponta para as pastas de fontes do macOS."""
    import os
    import tempfile
    env = dict(os.environ)
    if sys.platform != "darwin" or "FONTCONFIG_FILE" in env:
        return env
    folder = Path(tempfile.mkdtemp(prefix="motionlab-fonts-"))
    dirs = "".join(f"<dir>{Path(d).expanduser()}</dir>" for d in MACOS_FONT_DIRS)
    (folder / "fonts.conf").write_text(f'<?xml version="1.0"?><fontconfig>{dirs}<cachedir>{folder / "cache"}</cachedir></fontconfig>',
                                       encoding="utf-8")
    env["FONTCONFIG_FILE"] = str(folder / "fonts.conf")
    return env


def export_pdf(docx_path, pdf_path):
    """Exporta o PDF pelo Word (Windows) ou pelo LibreOffice. Devolve o nome do programa usado, ou None."""
    docx_path, pdf_path = Path(docx_path).resolve(), Path(pdf_path).resolve()
    if sys.platform == "win32":
        script = ("$ErrorActionPreference = 'Stop'; $word = New-Object -ComObject Word.Application; $word.Visible = $false; "
                  "try { $doc = $word.Documents.Open('%s', $false, $true); $doc.ExportAsFixedFormat('%s', 17, $false, 0, 0, 1, 1, 0, $true); $doc.Close($false) } "
                  "finally { $word.Quit() }") % (str(docx_path).replace("'", "''"), str(pdf_path).replace("'", "''"))
        result = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script], capture_output=True, text=True, timeout=180)
        if result.returncode == 0 and pdf_path.is_file():
            return "Microsoft Word"
    office = shutil.which("soffice") or shutil.which("libreoffice")
    if office:
        result = subprocess.run([office, "--headless", "--convert-to", "pdf", "--outdir", str(pdf_path.parent), str(docx_path)],
                                capture_output=True, text=True, timeout=180, env=_libreoffice_env())
        produced = pdf_path.parent / (docx_path.stem + ".pdf")
        if result.returncode == 0 and produced.is_file():
            if produced != pdf_path:
                produced.replace(pdf_path)
            return "LibreOffice"
    return None


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--source", default=str(SOURCE), help="Texto do relatório em Markdown.")
    parser.add_argument("--template", default=str(TEMPLATE), help="Template .docx da SBC.")
    parser.add_argument("--output", help="Arquivo .docx de saída; padrão: ao lado do Markdown, com o mesmo nome.")
    parser.add_argument("--pdf", action="store_true", help="Exporta também o PDF (Word no Windows, ou LibreOffice).")
    args = parser.parse_args(argv)
    source = Path(args.source)
    output = Path(args.output) if args.output else source.with_suffix(".docx")
    text = source.read_text(encoding="utf-8")
    document = build_document(parse_markdown(text), Path(args.template), source.parent)
    document.save(str(output))
    print(f"Relatório gravado em {output}")
    if "PREENCHER" in text:
        print("ATENÇÃO: o texto ainda tem um campo marcado com PREENCHER (e-mails dos autores).")
    if args.pdf:
        program = export_pdf(output, output.with_suffix(".pdf"))
        print(f"PDF exportado pelo {program}: {output.with_suffix('.pdf')}" if program else
              "PDF não exportado: abra o .docx no Word ou no Google Docs, com Times New Roman instalada, e exporte como PDF.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
