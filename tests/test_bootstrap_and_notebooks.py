"""Dataset bootstrap versionado, experimento de referência e notebooks executados."""
from __future__ import annotations

from collections import Counter
import json
from pathlib import Path

from ml.experiment import dataset_digest, validate_corpus
from ml.preprocessing.windowing import load_raw_records_from_path

ROOT = Path(__file__).resolve().parents[1]
BOOTSTRAP = ROOT / "data" / "bootstrap"
BOOTSTRAP_SHA256 = "38ad556df19ea33e45302984c9d817dee8d713fd1f186167c29d15a34235e6bb"


def _text(cell):
    source = cell["source"]
    return source if isinstance(source, str) else "".join(source)


def test_bootstrap_dataset_is_versioned_valid_and_unchanged():
    records = load_raw_records_from_path(BOOTSTRAP)
    validate_corpus(records, "synthetic")
    assert len(records) == 4303
    assert len({r.participant_id for r in records}) == 12
    assert len({r.session_id for r in records}) == 24
    assert set(Counter(r.label for r in records)) == {"NEUTRAL", "APPROACH", "RETREAT", "HOLD"}
    # Mesmo hash documentado no README do dataset e registrado pelo experimento.
    assert dataset_digest(records) == BOOTSTRAP_SHA256
    assert BOOTSTRAP_SHA256 in (BOOTSTRAP / "README.md").read_text(encoding="utf-8")


def test_eda_notebook_is_executed_and_draws_its_own_figures():
    notebook = json.loads((ROOT / "notebooks" / "01_eda_bootstrap.ipynb").read_text(encoding="utf-8"))
    code = [c for c in notebook["cells"] if c["cell_type"] == "code"]
    outputs = [o for c in code for o in c.get("outputs", [])]
    assert code and all(c.get("execution_count") for c in code), "Há células de código sem execução."
    assert not [o for o in outputs if o["output_type"] == "error"]
    assert not [o for o in outputs if o.get("name") == "stderr"], "O notebook versionado não deve trazer avisos."

    source = "\n".join(_text(c) for c in code)
    assert "pd.read_csv(DATASET)" in source and "motionlab_bootstrap.csv" in source
    assert ".describe()" in source and "isna()" in source          # estatísticas descritivas e ausentes
    assert "split_windows_grouped" in source                        # teste reservado antes da análise

    figures = [o for o in outputs if "image/png" in o.get("data", {})]
    assert len(figures) >= 5, "A especificação pede no mínimo cinco visualizações."
    assert source.count("plt.show()") >= len(figures)               # figuras desenhadas pelo próprio notebook
    markdown = "\n".join(_text(c) for c in notebook["cells"] if c["cell_type"] == "markdown")
    assert markdown.count("Interpretação") >= 5                     # com interpretação em texto
    assert "attachment:" not in markdown                            # nenhuma imagem colada


def _reference(name):
    return json.loads((ROOT / "reports" / "experimento" / name).read_text(encoding="utf-8"))


def test_reference_experiment_matches_the_versioned_dataset():
    manifest, evaluation = _reference("manifest.json"), _reference("evaluation.json")
    assert manifest["status"] == "complete" and manifest["cohort"] == "synthetic"
    assert manifest["dataset_sha256"] == BOOTSTRAP_SHA256 == evaluation["dataset_sha256"]
    assert evaluation["experiment_id"] == manifest["experiment_id"]
    models = set(evaluation["models"])
    assert {"logistic_regression_baseline", "rule_baseline", "decision_tree", "random_forest",
            "knn", "adaboost", "mlp_compact"} == models
    # Holdout, k-fold estratificado agrupado e leave-one-group-out, todos por participante.
    split = manifest["split"]
    assert split["strategy"] == "by_participant"
    assert not set(split["test_groups"]) & set(split["train_groups"] + split["validation_groups"])
    assert manifest["validation"]["group_kfold"]["method"] == "StratifiedGroupKFold"
    assert manifest["validation"]["leave_one_group_out"]["method"] == "LeaveOneGroupOut"
    for validation in manifest["validation"].values():
        assert set(validation["models"]) == models
    search = manifest["hyperparameter_search"]
    assert search["status"] == "evaluated" and search["method"] == "grid"
    assert all(family["trials"] for family in search["models"].values())
    assert manifest["model_comparison"]["status"] == "evaluated"
    dumped = json.dumps(manifest)
    for marker in (":\\\\", "/Users/", "/home/"):   # nenhum caminho absoluto da máquina que rodou
        assert marker not in dumped, marker


def test_modeling_notebook_is_executed_and_reads_the_reference_experiment():
    notebook = json.loads((ROOT / "notebooks" / "02_modelagem_validacao.ipynb").read_text(encoding="utf-8"))
    code = [c for c in notebook["cells"] if c["cell_type"] == "code"]
    outputs = [o for c in code for o in c.get("outputs", [])]
    assert code and all(c.get("execution_count") for c in code), "Há células de código sem execução."
    assert not [o for o in outputs if o["output_type"] == "error"]
    assert not [o for o in outputs if o.get("name") == "stderr"], "O notebook versionado não deve trazer avisos."
    source = "\n".join(_text(c) for c in code)
    assert '"reports" / "experimento"' in source and "manifest.json" in source
    figures = [o for o in outputs if "image/png" in o.get("data", {})]
    assert len(figures) >= 5
    printed = "\n".join(o.get("text", "") if isinstance(o.get("text", ""), str) else "".join(o["text"])
                        for o in outputs if o["output_type"] == "stream")
    printed += "\n".join(str(o.get("data", {}).get("text/plain", "")) for o in outputs)
    # O notebook versionado foi executado sobre o experimento de referência versionado.
    assert _reference("manifest.json")["experiment_id"] in printed
    markdown = "\n".join(_text(c) for c in notebook["cells"] if c["cell_type"] == "markdown")
    for topic in ("Holdout", "StratifiedGroupKFold", "LeaveOneGroupOut", "Grid Search", "Friedman", "Limitações"):
        assert topic in markdown, topic
