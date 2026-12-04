"""Relatório de AM no formato SBC: leitura do Markdown, regras de formato e números conferidos contra o experimento."""
from __future__ import annotations

import json
import math
from pathlib import Path
import re

import pytest

from ml import report_document as rd
from ml.report_assets import LABELS
from ml.validation import COMPACT_SEARCH_SPACES, FIT_GAP_LIMIT, FIT_TRAIN_FLOOR

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "reports/relatorio_aprendizado_maquina.md"
KEYS = {label: key for key, label in LABELS.items()}
KEYS.update({label.split(" (")[0]: key for key, label in LABELS.items()})   # a Tabela 2 usa o nome sem "(baseline)"

SAMPLE = """# Título do trabalho

Ana Silva, Bruno Souza

Instituição – Cidade, UF – Brasil

`{ana,bruno}@exemplo.org`

**Abstract.** One *short* paragraph.

**Resumo.** Um parágrafo curto.

## 1. Introdução

Primeiro parágrafo
em duas linhas.

Segundo parágrafo com **negrito**.

![Descrição](figuras/a.png)

**Figura 1. Legenda da figura**

**Tabela 1. Legenda da tabela**

| Modelo | Valor<br>médio |
|:---|---:|
| A | 0,5 |

## Referências

- Autor, A. (2020). Título. *Revista*, 1(2):3–4.
"""


def number(value, digits):
    """Número como aparece no relatório: vírgula decimal e sinal de menos tipográfico."""
    text = f"{value:.{digits}f}"
    if float(text) == 0:
        text = text.lstrip("-")
    return text.replace(".", ",").replace("-", "−")


@pytest.fixture(scope="module")
def blocks():
    return rd.parse_markdown(REPORT.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def tables(blocks):
    """Tabelas do relatório, pelo número: {1: (cabeçalho, linhas), ...}."""
    return {int(re.match(r"Tabela (\d+)\.", b["caption"]).group(1)): (b["header"], b["rows"]) for b in blocks if b["kind"] == "table"}


@pytest.fixture(scope="module")
def experiment():
    return json.loads((ROOT / "reports/figuras-am/tabelas.json").read_text(encoding="utf-8"))


def test_markdown_is_split_into_the_blocks_of_the_sbc_template():
    blocks = rd.parse_markdown(SAMPLE)
    assert [b["kind"] for b in blocks] == ["title", "authors", "address", "email", "abstract", "abstract", "section", "paragraph",
                                           "paragraph", "figure", "table", "section", "reference"]
    assert blocks[3]["text"] == "{ana,bruno}@exemplo.org"
    assert [(b["label"], b["text"]) for b in blocks[4:6]] == [("Abstract.", "One *short* paragraph."), ("Resumo.", "Um parágrafo curto.")]
    assert blocks[7]["text"] == "Primeiro parágrafo em duas linhas."
    assert blocks[9] == {"kind": "figure", "alt": "Descrição", "path": "figuras/a.png", "caption": "Figura 1. Legenda da figura"}
    assert blocks[10]["header"] == ["Modelo", "Valor<br>médio"] and blocks[10]["align"] == ["left", "right"]
    assert blocks[10]["rows"] == [["A", "0,5"]] and blocks[10]["caption"] == "Tabela 1. Legenda da tabela"
    assert rd.parse_inline("a **b** *c*") == [("a ", False, False, False), ("b", True, False, False), (" ", False, False, False),
                                              ("c", False, True, False)]
    with pytest.raises(ValueError, match="sem legenda"):
        rd.parse_markdown("## 1. Seção\n\n![x](a.png)\n\nTexto que não é legenda.")
    with pytest.raises(ValueError, match="irregular"):
        rd.parse_markdown("## 1. Seção\n\n**Tabela 1. Legenda**\n\n| a | b |\n|---|---|\n| 1 |")


def test_table_columns_fit_the_page_and_never_split_a_word():
    header = ["Modelo", "Valores avaliados", "Combinações", "F1"]
    rows = [["Random Forest", "árvores: 25; 50; **100** · profundidade: 4; 6; **8** · mín. por folha: **1**; 2; 4", "27", "0,932"]]
    widths = rd.column_widths(header, rows)
    assert sum(widths) == pytest.approx(rd.TEXT_WIDTH_CM)              # só a coluna larga cedeu espaço
    assert widths[0] > rd.text_width_cm("Random Forest") and widths[2] > rd.text_width_cm("Combinações", bold=True)
    assert widths[1] > rd.text_width_cm("profundidade:") and widths[1] < rd.text_width_cm(rd.plain(rows[0][1]))
    assert sum(rd.column_widths(["A", "B"], [["1", "2"]])) < 3            # tabela estreita não é esticada
    two_lines = rd.column_widths(["Validação<br>(5 folds)"], [["0,977"]])
    assert two_lines[0] < rd.column_widths(["Validação (5 folds)"], [["0,977"]])[0]
    with pytest.raises(ValueError, match="larga demais"):
        rd.column_widths(["x" * 20] * 12, [["y" * 20] * 12])


def test_caption_is_centred_only_when_it_fits_one_line():
    assert rd.caption_fits_one_line("Figura 5. Correlação de Pearson entre os onze atributos no desenvolvimento")
    assert not rd.caption_fits_one_line("Figura 2. Sessão simulada de exemplo: distância ao longo do tempo, com os trechos de cada gesto")
    assert not rd.caption_fits_one_line("W" * 45) and rd.caption_fits_one_line("i" * 45)   # mede a largura, não conta caracteres


def test_report_has_every_part_of_the_template_in_order(blocks):
    kinds = [b["kind"] for b in blocks]
    assert kinds[:6] == ["title", "authors", "address", "email", "abstract", "abstract"]
    assert [b["label"] for b in blocks[4:6]] == ["Abstract.", "Resumo."]
    sections = [b["text"] for b in blocks if b["kind"] == "section"]
    assert sections[-1] == "Referências"
    assert [s.split(".")[0] for s in sections[:-1]] == [str(i) for i in range(1, len(sections))]
    figures = [b for b in blocks if b["kind"] == "figure"]
    captions = [b["caption"] for b in blocks if b["kind"] == "table"]
    assert [f["caption"].split(".")[0] for f in figures] == [f"Figura {i}" for i in range(1, len(figures) + 1)]
    assert [c.split(".")[0] for c in captions] == [f"Tabela {i}" for i in range(1, len(captions) + 1)]
    assert all((REPORT.parent / f["path"]).is_file() for f in figures)
    seen = ""
    for block in blocks:                                               # figura e tabela vêm depois da primeira citação
        if block["kind"] == "paragraph":
            seen += " " + rd.plain(block["text"])
        elif block["kind"] in ("figure", "table"):
            label = block["caption"].split(".")[0]
            assert re.search(rf"{label}\b", seen), f"{label} aparece antes de ser citada no texto"


def test_every_citation_has_a_reference_and_every_reference_is_cited(blocks):
    references = [rd.plain(b["text"]) for b in blocks if b["kind"] == "reference"]
    assert references == sorted(references) and len(references) == len(set(references))
    body = " ".join(rd.plain(b["text"]) for b in blocks if b["kind"] == "paragraph")
    cited = set()
    for group in re.findall(r"\[([^\]]*\d{4})\]", body):
        for item in group.split(";"):
            year, authors = item.strip()[-4:], item.strip()[:-4].strip()
            first_author = re.split(r" et al\.| e ", authors)[0]
            matches = [r for r in references if r.startswith(first_author) and f"({year})" in r]
            assert len(matches) == 1, f"citação sem referência única: [{item.strip()}]"
            cited.add(matches[0])
    assert cited == set(references)


def test_report_tables_carry_the_numbers_of_the_experiment(blocks, tables, experiment):
    """As tabelas do texto são conferidas contra `tabelas.json`, gerado do experimento por `ml.report_assets`."""
    stats = experiment["descriptive_statistics_development"]
    header, rows = tables[1]
    assert len(rows) == len(stats) == 11
    for row in rows:
        values = stats[row[0].split(" ")[0]]
        assert row[1:] == [number(values[k], 2) for k in ("mean", "std", "min", "median", "max")], row[0]

    search = experiment["hyperparameter_search"]
    words = {"distance": "distância", "uniform": "uniforme"}

    def shown(value):
        if value is None:
            return "sem limite"
        if isinstance(value, list):
            return "×".join(str(v) for v in value)
        if isinstance(value, str):
            return words[value]
        return f"{value:g}".replace(".", ",")

    header, rows = tables[2]
    assert {KEYS[row[0]] for row in rows} == set(search)
    for row in rows:
        family = search[KEYS[row[0]]]
        listed = [part.split(": ")[1].replace("**", "").split("; ") for part in row[1].split(" · ")]
        assert listed == [[shown(v) for v in values] for values in family["search_space"].values()], row[0]   # a grade inteira
        assert re.findall(r"\*\*(.+?)\*\*", row[1]) == [shown(v) for v in family["best_params"].values()], row[0]
        assert row[2:] == [str(family["combinations"]), number(family["best_cv_f1_macro"], 3)], row[0]
        assert family["combinations"] == math.prod(len(values) for values in family["search_space"].values()), row[0]
    total = sum(family["combinations"] for family in search.values())
    body = " ".join(rd.plain(b["text"]) for b in blocks if b["kind"] == "paragraph")
    assert f"{total} combinações no total" in body

    folds, logo = (experiment["cross_validation"][m]["models"] for m in ("group_kfold", "leave_one_group_out"))
    labels = {"balanced": "equilibrado", "underfitting": "subajuste", "overfitting": "sobreajuste"}
    header, rows = tables[3]                                          # desenvolvimento: treino, validação, ajuste e LOGO
    assert {KEYS[row[0]] for row in rows} == set(folds) == set(logo)
    for row in rows:
        key = KEYS[row[0]]
        assert row[1:] == [number(folds[key]["train_f1_macro_mean"], 3),
                           f"{number(folds[key]['f1_macro_mean'], 3)} ± {number(folds[key]['f1_macro_std'], 3)}",
                           number(folds[key]["generalization_gap"], 3), labels[folds[key]["fit_diagnosis"]],
                           f"{number(logo[key]['f1_macro_mean'], 3)} ± {number(logo[key]['f1_macro_std'], 3)}"], row[0]

    header, rows = tables[5]                                          # teste reservado, com o intervalo de confiança
    assert {KEYS[row[0]] for row in rows} == set(experiment["holdout"])
    for row in rows:
        test = experiment["holdout"][KEYS[row[0]]]
        low, high = test["f1_macro_ci95"]
        assert low <= test["f1_macro"] <= high, row[0]
        assert row[1:] == [number(test["f1_macro"], 3), f"{number(low, 3)}–{number(high, 3)}", number(100 * test["accuracy"], 1) + "%",
                           number(100 * test["far_neutral"], 1) + "%", number(test["memory_flash_bytes"] / 1000, 1) + " kB"], row[0]

    comparison = experiment["model_comparison"]
    header, rows = tables[4]
    best = comparison["best_model"]
    assert rows[0] == [LABELS[best], number(comparison["mean_rank"][best], 2), "—", "—", "—", "—"]
    assert [KEYS[row[0]] for row in rows[1:]] == [pair["model"] for pair in comparison["pairwise_vs_best"]]
    for row, pair in zip(rows[1:], comparison["pairwise_vs_best"]):
        assert row[1:] == [number(comparison["mean_rank"][pair["model"]], 2), number(pair["mean_f1_difference"], 3),
                           number(pair["p_value"], 3), number(pair["p_value_holm"], 3), "sim" if pair["significant"] else "não"], row[0]
    assert f"estatística {number(comparison['friedman']['statistic'], 2)}" in body


def test_report_text_repeats_the_experiment_on_borders_fit_and_uncertainty(blocks, experiment):
    """O que o texto afirma sobre bordas da grade, ajuste, intervalo do teste e memória é o que o experimento registrou."""
    body = " ".join(rd.plain(b["text"]) for b in blocks if b["kind"] == "paragraph")

    search = experiment["hyperparameter_search"]                     # a Tabela 2 é a grade completa, sem vencedor em borda ampliável
    hits = [hit for family in search.values() for hit in family["boundary_hits"]]
    assert experiment["hyperparameter_profile"] == "full" and "nenhum está" in body
    assert hits and all(hit["natural_floor"] and not hit["expandable"] for hit in hits)
    assert f"{sum(math.prod(len(v) for v in space.values()) for space in COMPACT_SEARCH_SPACES.values())} combinações" in body

    folds = experiment["cross_validation"]["group_kfold"]["models"]  # o diagnóstico de ajuste é o do manifesto
    diagnosis = {key: model["fit_diagnosis"] for key, model in folds.items()}
    assert [key for key, label in diagnosis.items() if label == "underfitting"] == ["rule_baseline"]
    assert "overfitting" not in diagnosis.values() and "nenhum modelo está em sobreajuste" in body
    assert f"em mais de {number(FIT_GAP_LIMIT, 2)}" in body and f"fica abaixo de {number(FIT_TRAIN_FLOOR, 2)}" in body

    selected, baseline = experiment["selected_model"], "logistic_regression_baseline"
    for key in (selected, baseline):                                   # intervalo de confiança do teste dos dois modelos do topo
        low, high = experiment["holdout"][key]["f1_macro_ci95"]
        assert f"{number(low, 3)} a {number(high, 3)}" in body, key
    difference = experiment["selected_vs_baseline_test_diff"]
    assert (difference["selected_model"], difference["baseline_model"]) == (selected, baseline)
    low, high = difference["ci95"]
    assert f"de {number(low, 3)} a {number(high, 3)} em torno de {number(difference['point'], 3)}" in body
    assert (low <= 0 <= high) == ("inclui o zero" in body)
    assert f"{difference['ci_n_blocks']} blocos" in body and f"{difference['n_resamples']:,}".replace(",", ".") + " vezes" in body

    memory = {key: experiment["holdout"][key]["memory_flash_bytes"] for key in (selected, baseline)}   # um só número de memória
    assert f"{memory[selected]:,}".replace(",", ".") + " bytes de flash" in body
    assert f"cerca de {round(memory[selected] / memory[baseline])} vezes menor" in body
    assert f"{experiment['export']['estimated_stack_sram_bytes']} bytes de pilha" in body
    assert str(experiment["export"]["estimated_flash_bytes"]) not in body.replace(".", "")


def test_report_names_the_reference_experiment(blocks):
    manifest = json.loads((ROOT / "reports/experimento/manifest.json").read_text(encoding="utf-8"))
    body = " ".join(rd.plain(b["text"]) for b in blocks if b["kind"] == "paragraph")
    assert manifest["experiment_id"] in body and manifest["dataset_sha256"][:8] in body
    assert manifest["environment"]["git_head"][:7] in body and manifest["environment"]["git_dirty"] is False
    assert f"{manifest['samples']:,}".replace(",", ".") + " leituras" in body
    assert f"{manifest['windows']:,}".replace(",", ".") + " janelas" in body


def test_document_follows_the_sbc_format(blocks):
    pytest.importorskip("docx")
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Pt

    document = rd.build_document(blocks, rd.TEMPLATE, REPORT.parent)
    section = document.sections[0]
    assert (round(section.page_width.cm, 1), round(section.page_height.cm, 1)) == (21.0, 29.7)
    margins = (section.top_margin, section.bottom_margin, section.left_margin, section.right_margin)
    assert [round(m.cm, 1) for m in margins] == [3.5, 2.5, 3.0, 3.0]
    assert not any(p.text.strip() for p in section.header.paragraphs + section.footer.paragraphs)   # sem cabeçalho, rodapé ou número

    properties = document.core_properties                     # o PDF exportado mostra título e autores
    assert (properties.title, properties.author, properties.language) == (blocks[0]["text"], blocks[1]["text"], "pt-BR")

    kinds = [b["kind"] for b in blocks]
    figures, tables = kinds.count("figure"), kinds.count("table")
    paragraphs = document.paragraphs
    assert len(paragraphs) == len(blocks) + figures and len(document.tables) == tables and len(document.inline_shapes) == figures

    def look(paragraph):
        run = next(r for r in paragraph.runs if r.text.strip())
        return run.font.name, run.font.size, bool(run.font.bold), bool(run.font.italic)

    title, authors, address, email, abstract, resumo = paragraphs[:6]
    assert look(title) == ("Times", Pt(16), True, False) and title.alignment == WD_ALIGN_PARAGRAPH.CENTER
    assert look(authors) == ("Times", Pt(12), True, False) and look(address) == ("Times", Pt(12), False, False)
    assert look(email) == ("Courier New", Pt(10), False, False)
    for paragraph in (abstract, resumo):
        assert all(r.font.italic and r.font.size == Pt(12) for r in paragraph.runs)
        fmt = paragraph.paragraph_format
        assert round(fmt.left_indent.cm, 1) == round(fmt.right_indent.cm, 1) == 0.8 and paragraph.alignment == WD_ALIGN_PARAGRAPH.JUSTIFY

    headings = [p for p in paragraphs if re.match(r"\d+\. |Referências$", p.text)]
    assert len(headings) == kinds.count("section")
    assert all(look(p) == ("Times", Pt(13), True, False) and p.alignment == WD_ALIGN_PARAGRAPH.LEFT for p in headings)

    captions = [p for p in paragraphs if re.match(r"(Figura|Tabela) \d+\. ", p.text) and look(p)[0] == "Helvetica Neue"]
    assert len(captions) == figures + tables
    for paragraph in captions:
        assert look(paragraph) == ("Helvetica Neue", Pt(10), True, False)
        expected = WD_ALIGN_PARAGRAPH.CENTER if rd.caption_fits_one_line(paragraph.text) else WD_ALIGN_PARAGRAPH.JUSTIFY
        assert paragraph.alignment == expected, paragraph.text
    assert {p.alignment for p in captions} == {WD_ALIGN_PARAGRAPH.CENTER, WD_ALIGN_PARAGRAPH.JUSTIFY}

    # Corpo: sem formatação direta (Times 12 justificado vem do template); recuo por tabulação só depois do 1º parágrafo da seção.
    first = paragraphs[kinds.index("section") + 1]
    second = paragraphs[kinds.index("section") + 2]
    assert not first.text.startswith("\t") and second.text.startswith("\t") and first.alignment is None
    for table in document.tables:
        assert sum(column.width.cm for column in table.columns) <= rd.TEXT_WIDTH_CM + 0.01
        assert all(run.font.size == Pt(10) for row in table.rows for cell in row.cells for p in cell.paragraphs for run in p.runs)
    assert all(shape.width.cm <= rd.TEXT_WIDTH_CM + 0.01 for shape in document.inline_shapes)


def test_committed_docx_is_the_one_generated_from_the_markdown(blocks):
    docx = pytest.importorskip("docx")

    def content(document):
        return [p.text for p in document.paragraphs] + [cell.text for table in document.tables for row in table.rows for cell in row.cells]

    built = rd.build_document(blocks, rd.TEMPLATE, REPORT.parent)
    committed = docx.Document(str(REPORT.with_suffix(".docx")))
    assert content(committed) == content(built), "O .docx está desatualizado: rode `python -m ml.report_document --pdf`."
    assert len(committed.inline_shapes) == len(built.inline_shapes)
    assert REPORT.with_suffix(".pdf").read_bytes()[:5] == b"%PDF-"


def test_real_cohort_tables_carry_the_numbers_of_the_real_experiment(blocks, tables):
    """Tabelas 6 a 8 (dados reais) conferidas contra o experimento real, o comparativo simulado × real × misto e a
    calibração do estabilizador."""
    real = json.loads((ROOT / "reports/figuras-am-real/tabelas.json").read_text(encoding="utf-8"))
    manifest = json.loads((ROOT / "reports/experimento_real/manifest.json").read_text(encoding="utf-8"))
    comparison = json.loads((ROOT / "reports/experimento_real/sim2real.json").read_text(encoding="utf-8"))
    assert real["experiment_id"] == manifest["experiment_id"] and manifest["cohort"] == "real"
    labels = {"balanced": "equilibrado", "underfitting": "subajuste", "overfitting": "sobreajuste"}

    folds, holdout = real["cross_validation"]["group_kfold"]["models"], real["holdout"]
    header, rows = tables[6]
    assert {KEYS[row[0]] for row in rows} == set(folds) == set(holdout)
    for row in rows:
        key, test = KEYS[row[0]], holdout[KEYS[row[0]]]
        low, high = test["f1_macro_ci95"]
        assert row[1:] == [number(folds[key]["train_f1_macro_mean"], 3),
                           f"{number(folds[key]['f1_macro_mean'], 3)} ± {number(folds[key]['f1_macro_std'], 3)}",
                           labels[folds[key]["fit_diagnosis"]], number(test["f1_macro"], 3), f"{number(low, 3)}–{number(high, 3)}",
                           number(100 * test["far_neutral"], 1) + "%", number(test["memory_flash_bytes"] / 1000, 1) + " kB"], row[0]

    header, rows = tables[7]
    summary = comparison["summary"]
    assert {KEYS[row[0]] for row in rows} == set(summary["real"])
    for row in rows:
        key = KEYS[row[0]]
        assert row[1:] == [f"{number(summary[r][key]['f1_macro_mean'], 3)} ± {number(summary[r][key]['f1_macro_std'], 3)}"
                           for r in ("simulado", "real", "misto")], row[0]

    body = " ".join(rd.plain(b["text"]) for b in blocks if b["kind"] == "paragraph")
    assert manifest["experiment_id"] in body and manifest["environment"]["git_head"][:7] in body
    assert manifest["dataset_sha256"][:8] in body and manifest["environment"]["git_dirty"] is False
    assert f"{manifest['samples']:,}".replace(",", ".") + " leituras" in body
    assert f"{manifest['windows']:,}".replace(",", ".") + " janelas" in body
    assert manifest["selected_model"] == "mlp_compact" and manifest["export"]["cpp_parity"]["passed"]
    difference = real["selected_vs_baseline_test_diff"]
    low, high = difference["ci95"]
    assert f"+{number(difference['point'], 3)}, com IC de {number(low, 3)} a {number(high, 3)} em {difference['ci_n_blocks']} blocos" in body
    assert f"p = {number(manifest['model_comparison']['friedman']['p_value'], 3)}" in body
    stress = manifest["stress_test"]["models"]
    assert all(m["false_activation_rate_neutral"] == 1.0 for m in stress.values())
    f1 = [m["f1_macro"] for m in stress.values()]
    assert f"entre {number(min(f1), 2)} e {number(max(f1), 2)}" in body           # modelo final de cada família
    regimes = [m["f1_macro"] for r in comparison["stress_test"]["regimes"].values() for m in r.values() if "f1_macro" in m]
    assert f"nos três regimes do comparativo, entre {number(min(regimes), 2)} e {number(max(regimes), 2)}" in body
    assert comparison["hyperparameter_selection"] == "nested_grid_search_per_fold_and_regime"

    robustness = json.loads((ROOT / "reports/experimento_real/robustez.json").read_text(encoding="utf-8"))
    seeds = robustness["seed_variation"]["mlp_compact"]
    assert (f"{number(seeds['mean'], 3)} ± {number(seeds['std'], 3)} (de {number(seeds['min'], 3)} a "
            f"{number(seeds['max'], 3)})") in body
    assert seeds["min"] > robustness["seed_variation"]["logistic_regression_baseline"]["max"]   # pior caso supera o baseline
    restored = robustness["exclusion_sensitivity"]
    assert (f"de {number(restored['with_exclusions']['mlp_compact']['mean'], 3)} a "
            f"{number(restored['segments_restored']['mlp_compact']['mean'], 3)}") in body
    weighting = robustness["sample_weighting"]["schemes"]                     # pesos por amostra: sensibilidade
    assert (f"({number(weighting['none']['mean_f1_macro'], 3)} para "
            f"{number(weighting['class']['mean_f1_macro'], 3)})") in body
    assert f"({number(weighting['class_participant']['mean_f1_macro'], 3)})" in body

    # Tabela 8: estabilizador calibrado só com previsões fora do treino; teste e estresse avaliados depois.
    from dataclasses import asdict
    from ml.schemas import StabilizerConfig
    stabilizer = json.loads((ROOT / "reports/experimento_real/estabilizador.json").read_text(encoding="utf-8"))
    assert stabilizer["experiment_id"] == manifest["experiment_id"]
    held_out = stabilizer["test_groups"] + stabilizer["stress_groups"]
    assert not set(held_out) & set(stabilizer["development_groups"])
    cal, frozen = stabilizer["calibration"], stabilizer["frozen_evaluation"]
    assert cal["original"]["config"] == asdict(StabilizerConfig())             # o padrão do runtime não mudou
    expected = [(p, cal["original"]["per_person"][p], cal["selected"]["per_person"][p]) for p in stabilizer["development_groups"]]
    expected += [(p, frozen["original"][p], frozen["selected"][p]) for p in held_out]
    header, rows = tables[8]
    assert [row[0].split()[0] for row in rows] == [p for p, _, _ in expected]
    for row, (person, before, after) in zip(rows, expected):
        assert row[1:] == [f"{before['matched_episodes']}/{before['true_episodes']} → {after['matched_episodes']}/{after['true_episodes']}",
                           f"{before['duplicate_activations']} → {after['duplicate_activations']}",
                           f"{before['false_activations']} → {after['false_activations']}",
                           f"{number(before['undue_per_min'], 1)} → {number(after['undue_per_min'], 1)}",
                           f"{number(before['event_f1'], 2)} → {number(after['event_f1'], 2)}"], person
    assert f"grade de {cal['configs_evaluated']} configurações" in body
