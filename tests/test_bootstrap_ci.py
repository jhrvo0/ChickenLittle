"""IC 95% do F1-macro no teste por bootstrap de blocos e diferença pareada selecionado × baseline."""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import replace
import json
import random
from types import SimpleNamespace

import numpy as np
import pytest
from sklearn.metrics import f1_score

from ml.collection.synthetic import generate_synthetic_corpus, generate_synthetic_session
from ml.evaluation.metrics import (
    BOOTSTRAP_CI_BLOCK,
    BOOTSTRAP_CI_METHOD,
    bootstrap_f1_ci,
    bootstrap_f1_difference_ci,
    contiguous_label_blocks,
)
from ml.evaluation.report import format_evaluation_markdown, generate_evaluation_report
from ml.preprocessing import preprocess_records
from ml.schemas import FEATURE_NAMES, PreprocessingConfig, WindowSample
from ml.training import TrainingConfig, train_candidate_models, windows_to_xy

STEP_MS = 140  # passo de 2 leituras de 70 ms entre janelas vizinhas


def _session(participant, session, labels):
    """Uma janela por rótulo, em ordem temporal, como o janelamento produz."""
    return [WindowSample(participant_id=participant, session_id=session, start_ts_ms=i * STEP_MS,
                         end_ts_ms=i * STEP_MS + 630, label=label, features=(0.0,) * len(FEATURE_NAMES))
            for i, label in enumerate(labels)]


def _clustered(n_blocks=40, block_size=8, wrong_blocks=range(0, 40, 7), n_classes=4):
    """Episódios de mesmo tamanho; cada bloco de `wrong_blocks` é errado por inteiro (erros em rajada)."""
    blocks = np.repeat(np.arange(n_blocks), block_size)
    y = blocks % n_classes
    pred = y.copy()
    for b in wrong_blocks:
        pred[blocks == b] = (y[blocks == b] + 1) % n_classes
    return y, pred, blocks


def test_blocks_follow_session_and_time_order_whatever_the_input_order():
    s1 = _session("p1", "s1", ["NEUTRAL", "NEUTRAL", "APPROACH", "APPROACH", "APPROACH", "NEUTRAL", "NEUTRAL"])
    s2 = _session("p2", "s2", ["NEUTRAL", "HOLD", "HOLD", "RETREAT", "NEUTRAL", "NEUTRAL"])
    # Os dois NEUTRAL de s1 são episódios distintos; o fim de s1 e o início de s2 também.
    expected = [0, 0, 1, 1, 1, 2, 2] + [3, 4, 4, 5, 6, 6]
    ordered = s1 + s2
    order = list(range(len(ordered)))
    random.Random(7).shuffle(order)
    blocks = contiguous_label_blocks([ordered[i] for i in order])
    assert blocks.tolist() == [expected[i] for i in order]
    # Sessões homônimas de participantes diferentes não se fundem.
    twins = _session("p1", "s", ["HOLD", "HOLD"]) + _session("p2", "s", ["HOLD", "HOLD"])
    assert contiguous_label_blocks(twins).tolist() == [0, 0, 1, 1]
    assert contiguous_label_blocks([]).tolist() == []


@pytest.mark.parametrize("seed", range(6))
def test_point_estimate_matches_sklearn_with_fixed_labels(seed):
    rng = np.random.default_rng(seed)
    y = rng.integers(0, 3, 120)  # classe 3 ausente do teste
    pred = rng.integers(0, 4, 120)
    pred[:10] = 3  # prevista sem existir: só falsos positivos
    blocks = np.repeat(np.arange(24), 5)
    expected = f1_score(y, pred, labels=[0, 1, 2, 3], average="macro", zero_division=0)
    result = bootstrap_f1_ci(y, pred, blocks, n_resamples=50, seed=seed)
    assert result["point"] == pytest.approx(expected, abs=1e-12)
    assert bootstrap_f1_ci(y, pred, blocks, n_resamples=50, seed=seed, n_classes=4) == result
    # Duas classes sem suporte nem previsão continuam no denominador do macro.
    y2, pred2 = y % 2, pred % 2
    expected2 = f1_score(y2, pred2, labels=[0, 1, 2, 3], average="macro", zero_division=0)
    assert bootstrap_f1_ci(y2, pred2, blocks, n_resamples=50)["point"] == pytest.approx(expected2, abs=1e-12)
    assert expected2 <= 0.5


def test_interval_contains_point_and_is_reproducible_with_the_seed():
    y, pred, blocks = _clustered()
    result = bootstrap_f1_ci(y, pred, blocks, n_resamples=2000, seed=42)
    low, high = result["ci"]
    assert low <= result["point"] <= high and low < high
    assert result["n_blocks"] == 40 and result["n_windows"] == 320 and result["n_resamples"] == 2000
    assert result["method"] == BOOTSTRAP_CI_METHOD
    assert bootstrap_f1_ci(y, pred, blocks, n_resamples=2000, seed=42) == result
    assert bootstrap_f1_ci(y, pred, blocks, n_resamples=2000, seed=7)["ci"] != result["ci"]
    # Identificadores de bloco quaisquer (aqui, texto) dão o mesmo resultado que os inteiros.
    assert bootstrap_f1_ci(y, pred, [f"b{b:03d}" for b in blocks], seed=42)["ci"] == result["ci"]


def test_perfect_predictions_give_a_degenerate_interval():
    y, _, blocks = _clustered()
    result = bootstrap_f1_ci(y, y.copy(), blocks, seed=3)
    assert result["point"] == 1.0 and result["ci"] == [1.0, 1.0]


def test_block_resampling_is_wider_than_window_resampling_when_errors_cluster():
    """O motivo do método: com erros em rajada, reamostrar janelas subestima a incerteza."""
    y, pred, blocks = _clustered()
    by_block = bootstrap_f1_ci(y, pred, blocks, seed=11)
    by_window = bootstrap_f1_ci(y, pred, np.arange(len(y)), seed=11)
    assert by_block["point"] == by_window["point"]
    width_block = by_block["ci"][1] - by_block["ci"][0]
    width_window = by_window["ci"][1] - by_window["ci"][0]
    assert width_block > 1.8 * width_window


def test_invalid_inputs_are_rejected():
    y, pred, blocks = _clustered()
    with pytest.raises(ValueError, match="comprimento"):
        bootstrap_f1_ci(y, pred[:-1], blocks)
    with pytest.raises(ValueError, match="comprimento"):
        bootstrap_f1_difference_ci(y, pred, pred, blocks[:-1])
    with pytest.raises(ValueError, match="ao menos uma"):
        bootstrap_f1_ci([], [], [])


def test_paired_difference_is_exactly_zero_for_identical_predictions():
    y, pred, blocks = _clustered()
    diff = bootstrap_f1_difference_ci(y, pred, pred.copy(), blocks)
    assert diff["point"] == 0.0 and diff["mean"] == 0.0 and diff["ci"] == [0.0, 0.0]


def test_paired_difference_has_coherent_sign_and_shares_the_resamples():
    y, worse, blocks = _clustered(wrong_blocks=range(0, 40, 3))
    better = y.copy()
    diff = bootstrap_f1_difference_ci(y, better, worse, blocks, seed=5)
    assert diff["point"] > 0 and diff["ci"][0] > 0 and diff["mean"] > 0
    assert diff["method"] == "paired_" + BOOTSTRAP_CI_METHOD and diff["n_blocks"] == 40
    mirrored = bootstrap_f1_difference_ci(y, worse, better, blocks, seed=5)
    assert mirrored["point"] == pytest.approx(-diff["point"])
    assert mirrored["ci"] == pytest.approx([-diff["ci"][1], -diff["ci"][0]])
    # Mesmas reamostragens: a média das diferenças é a diferença das médias de cada modelo com a mesma seed.
    a = bootstrap_f1_ci(y, better, blocks, seed=5)
    b = bootstrap_f1_ci(y, worse, blocks, seed=5)
    assert diff["point_a"] == a["point"] and diff["point_b"] == b["point"]
    assert diff["point"] == pytest.approx(a["point"] - b["point"])
    assert diff["mean"] == pytest.approx(a["mean"] - b["mean"], abs=1e-12)
    # Com reamostragens independentes (outra seed para b), a igualdade deixa de valer.
    independent = bootstrap_f1_ci(y, worse, blocks, seed=6)
    assert abs(diff["mean"] - (a["mean"] - independent["mean"])) > 1e-6


@pytest.fixture(scope="module")
def trained():
    raw = []
    for p in range(1, 5):
        for s in range(1, 3):
            raw.extend(generate_synthetic_session(participant_id=f"p{p:02d}", session_id=f"p{p:02d}_s{s:02d}",
                                                  seed=100 * p + s, participant_bias_cm=(p - 2.5) * 1.2))
    windows = preprocess_records(raw, config=PreprocessingConfig())
    cfg = TrainingConfig(seed=42, rf_n_estimators=3, mlp_max_iter=80, include_learned_baseline=True)
    bundles, split = train_candidate_models(windows, training_config=cfg)
    return bundles, split


@pytest.fixture(scope="module")
def report(trained):
    bundles, split = trained
    return generate_evaluation_report(bundles, split.test)


def test_report_has_interval_for_every_model_and_paired_difference_on_top(trained, report):
    bundles, split = trained
    assert set(report["models"]) == set(bundles)
    for name, m in report["models"].items():
        low, high = m["test_f1_macro_ci95"]
        assert 0.0 <= low <= high <= 1.0
        assert m["ci_method"] == BOOTSTRAP_CI_METHOD and m["ci_block"] == BOOTSTRAP_CI_BLOCK
        assert m["n_resamples"] == 2000 and m["ci_n_blocks"] > 1 and m["ci_status"] == "evaluated"
        assert m["ci_seed"] == 42  # seed do experimento (TrainingConfig.seed)
        # Reprodutível: recalcular com a mesma seed sobre as janelas que `windows_to_xy` mantém dá o mesmo IC.
        kept = [w for w in split.test if w.label in bundles[name].class_names]
        X, y = windows_to_xy(split.test, bundles[name].class_names)
        again = bootstrap_f1_ci(y, bundles[name].estimator.predict(X), contiguous_label_blocks(kept), seed=42)
        assert [round(v, 4) for v in again["ci"]] == m["test_f1_macro_ci95"]
        assert round(again["point"], 4) == m["test_f1_macro"]
        assert again["n_blocks"] == m["ci_n_blocks"]

    diff = report["selected_vs_baseline_test_diff"]
    assert diff["status"] == "evaluated"
    assert diff["selected_model"] == report["recommended_model"] != "logistic_regression_baseline"
    assert diff["baseline_model"] == "logistic_regression_baseline"
    selected, baseline = report["models"][diff["selected_model"]], report["models"]["logistic_regression_baseline"]
    assert diff["point"] == pytest.approx(selected["test_f1_macro"] - baseline["test_f1_macro"], abs=2e-4)
    assert diff["ci95"][0] <= diff["ci95"][1] and isinstance(diff["mean"], float)
    assert diff["ci_method"] == "paired_" + BOOTSTRAP_CI_METHOD and diff["ci_block"] == BOOTSTRAP_CI_BLOCK
    assert diff["n_resamples"] == 2000 and diff["ci_n_blocks"] == selected["ci_n_blocks"]
    assert "não a variação entre pessoas" in diff["caveat"]
    json.dumps(report)  # serializável como evaluation.json

    again = generate_evaluation_report(bundles, split.test)
    assert again["selected_vs_baseline_test_diff"] == diff
    assert {n: m["test_f1_macro_ci95"] for n, m in again["models"].items()} == {
        n: m["test_f1_macro_ci95"] for n, m in report["models"].items()}

    markdown = format_evaluation_markdown(report)
    for m in report["models"].values():
        low, high = m["test_f1_macro_ci95"]
        assert f"`{m['test_f1_macro']:.4f}` (IC 95% `[{low:.4f}, {high:.4f}]`" in markdown
    assert "Selecionado − baseline (`logistic_regression_baseline`)" in markdown


def test_paired_difference_falls_back_to_rules_and_reports_status_without_numbers(trained):
    bundles, split = trained
    without_learned = {n: b for n, b in bundles.items() if n != "logistic_regression_baseline"}
    diff = generate_evaluation_report(without_learned, split.test, bootstrap_resamples=200)["selected_vs_baseline_test_diff"]
    assert diff["baseline_model"] == "rule_baseline" and diff["status"] == "evaluated" and diff["n_resamples"] == 200

    no_baseline = {n: b for n, b in without_learned.items() if n != "rule_baseline"}
    diff = generate_evaluation_report(no_baseline, split.test, bootstrap_resamples=200)["selected_vs_baseline_test_diff"]
    assert diff["status"] == "no_baseline" and diff["baseline_model"] is None and diff["reason"]
    assert not {"point", "mean", "ci95"} & set(diff)

    only_rules = {"rule_baseline": bundles["rule_baseline"]}
    report = generate_evaluation_report(only_rules, split.test, bootstrap_resamples=200)
    diff = report["selected_vs_baseline_test_diff"]
    assert diff["status"] == "selected_is_baseline" and diff["selected_model"] == "rule_baseline"
    assert not {"point", "mean", "ci95"} & set(diff)
    assert "não estimado (`selected_is_baseline`)" in format_evaluation_markdown(report)


def test_report_blocks_follow_the_windows_kept_by_windows_to_xy(trained):
    """Janelas de classes fora do modelo são descartadas de `y`; os blocos precisam acompanhar o descarte."""
    bundles, split = trained
    extra = [replace(w, label="IMPULSE", participant_id="extra", session_id="extra_s01") for w in split.test[:12]]
    mixed = list(split.test)
    for i, w in enumerate(extra):
        mixed.insert(3 + 5 * i, w)
    base = generate_evaluation_report(bundles, split.test, bootstrap_resamples=300)
    with_extra = generate_evaluation_report(bundles, mixed, bootstrap_resamples=300)
    for name in bundles:
        for key in ("test_f1_macro", "test_f1_macro_ci95", "ci_n_blocks"):
            assert with_extra["models"][name][key] == base["models"][name][key]
    for key in ("point", "mean", "ci95"):
        assert with_extra["selected_vs_baseline_test_diff"][key] == base["selected_vs_baseline_test_diff"][key]


class _FakeMlflow:
    """O mínimo da API do MLflow usada por `_log_candidate`, guardando as métricas registradas."""

    def __init__(self):
        self.metrics = {}
        self.sklearn = SimpleNamespace(log_model=lambda *args, **kwargs: SimpleNamespace(model_uri="models:/fake"))

    @contextmanager
    def start_run(self, **kwargs):
        yield SimpleNamespace(info=SimpleNamespace(run_id="run", experiment_id="exp"))

    def log_params(self, params):
        pass

    def log_metrics(self, metrics):
        self.metrics.update(metrics)

    def log_metric(self, key, value):
        self.metrics[key] = value

    def set_tag(self, key, value):
        pass

    def log_artifact(self, *args, **kwargs):
        pass


def test_mlflow_logs_interval_bounds_and_tolerates_old_reports(trained, report, tmp_path):
    from ml.tracking import _log_candidate
    bundles, _ = trained
    name = report["recommended_model"]
    fake = _FakeMlflow()
    _log_candidate(fake, name, bundles[name], "comparison", {}, {"validation": {}}, report, tmp_path)
    low, high = report["models"][name]["test_f1_macro_ci95"]
    assert fake.metrics["test_f1_ci_low"] == low and fake.metrics["test_f1_ci_high"] == high
    assert fake.metrics["test_f1_macro"] == report["models"][name]["test_f1_macro"]

    legacy_metrics = {k: v for k, v in report["models"][name].items() if k != "test_f1_macro_ci95"}
    legacy = _FakeMlflow()
    _log_candidate(legacy, name, bundles[name], "comparison", {}, {"validation": {}}, {"models": {name: legacy_metrics}}, tmp_path)
    assert "test_f1_macro" in legacy.metrics and not {"test_f1_ci_low", "test_f1_ci_high"} & set(legacy.metrics)


@pytest.fixture(scope="module")
def experiment_run(tmp_path_factory):
    pytest.importorskip("matplotlib")
    from ml.experiment import run_experiment
    root = tmp_path_factory.mktemp("bootstrap_ci")
    generate_synthetic_corpus(root / "raw", n_participants=5, sessions_per_participant=1, write_csv=False)
    return run_experiment(root / "raw", cohort="synthetic", output_root=root / "runs",
                          training_config=TrainingConfig(rf_n_estimators=3, mlp_max_iter=80, include_learned_baseline=True))


def test_experiment_evaluation_json_and_report_tables_carry_the_intervals(experiment_run, tmp_path):
    from ml.report_assets import build
    manifest = json.loads((experiment_run / "manifest.json").read_text(encoding="utf-8"))
    report = json.loads((experiment_run / "evaluation.json").read_text(encoding="utf-8"))
    for m in report["models"].values():
        assert len(m["test_f1_macro_ci95"]) == 2 and m["ci_method"] == BOOTSTRAP_CI_METHOD and m["n_resamples"] == 2000
    diff = report["selected_vs_baseline_test_diff"]
    assert diff["status"] == "evaluated" and diff["selected_model"] == manifest["selected_model"]
    assert diff["baseline_model"] == "logistic_regression_baseline"
    assert "IC 95%" in (experiment_run / "evaluation.md").read_text(encoding="utf-8")

    target = tmp_path / "figuras"
    build(experiment_run, target)
    tables = json.loads((target / "tabelas.json").read_text(encoding="utf-8"))
    assert {n: t["f1_macro_ci95"] for n, t in tables["holdout"].items()} == {
        n: m["test_f1_macro_ci95"] for n, m in report["models"].items()}
    assert tables["selected_vs_baseline_test_diff"] == diff
