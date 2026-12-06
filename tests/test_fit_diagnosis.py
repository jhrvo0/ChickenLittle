"""Diagnóstico de ajuste (`fit_diagnosis`): sobreajuste antes de subajuste, piso de treino e limiares exatos."""
from __future__ import annotations

import inspect
import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from sklearn.dummy import DummyClassifier
from sklearn.neighbors import KNeighborsClassifier

from ml import validation
from ml.academic_notebook import _fit_rule_text, build_notebook
from ml.schemas import FEATURE_NAMES
from ml.validation import FIT_GAP_LIMIT, FIT_TRAIN_FLOOR, _fit_diagnosis, cross_validate_grouped

ROOT = Path(__file__).resolve().parents[1]


def test_thresholds_are_the_project_conventions():
    assert FIT_GAP_LIMIT == 0.10 and FIT_TRAIN_FLOOR == 0.75
    parameters = inspect.signature(_fit_diagnosis).parameters
    assert parameters["gap_limit"].default == FIT_GAP_LIMIT
    assert parameters["train_floor"].default == FIT_TRAIN_FLOOR


def test_low_train_with_small_gap_is_underfitting():
    # O caso do AdaBoost com tocos: treino 0,66 e validação 0,63, perto um do outro e baixos.
    assert _fit_diagnosis([0.66], [0.63]) == "underfitting"
    assert _fit_diagnosis([0.53, 0.53], [0.53, 0.53]) == "underfitting"


def test_large_gap_is_overfitting():
    assert _fit_diagnosis([1.0], [0.85]) == "overfitting"
    assert _fit_diagnosis([0.99, 1.0, 0.98], [0.80, 0.82, 0.84]) == "overfitting"


def test_high_train_with_small_gap_is_balanced():
    assert _fit_diagnosis([0.98], [0.93]) == "balanced"
    assert _fit_diagnosis([0.994, 0.993], [0.977, 0.978]) == "balanced"


def test_without_validation_values_is_pending():
    assert _fit_diagnosis([], []) == "pending"
    assert _fit_diagnosis([0.9], []) == "pending"


def test_overfitting_is_checked_before_underfitting():
    # Treino abaixo do piso, mas a diferença (0,15) passa do limite: o rótulo é sobreajuste.
    assert _fit_diagnosis([0.70], [0.55]) == "overfitting"


@pytest.mark.parametrize("train, val", [
    ([0.85], [0.75]),
    ([0.81], [0.71]),                     # 0,81 − 0,71 dá 0,10000000000000009 em ponto flutuante
    ([0.81] * 5, [0.71] * 5),
])
def test_gap_equal_to_limit_is_not_overfitting(train, val):
    assert _fit_diagnosis(train, val) == "balanced"


def test_gap_just_above_limit_is_overfitting():
    assert _fit_diagnosis([0.86], [0.75]) == "overfitting"
    assert _fit_diagnosis([0.9], [0.799]) == "overfitting"


@pytest.mark.parametrize("train", [
    [0.75],
    [0.74, 0.76],
    [0.73, 0.74, 0.75, 0.76, 0.77],       # média 0,7499999999999999 em ponto flutuante
])
def test_train_equal_to_floor_is_not_underfitting(train):
    assert _fit_diagnosis(train, [0.70] * len(train)) == "balanced"


def test_train_just_below_floor_is_underfitting():
    assert _fit_diagnosis([0.749], [0.70]) == "underfitting"


def _reference_models():
    manifest = json.loads((ROOT / "reports" / "experimento" / "manifest.json").read_text(encoding="utf-8"))
    for method, cv in manifest["validation"].items():
        for name, model in cv["models"].items():
            yield f"{method}/{name}", model


def test_reference_experiment_numbers_follow_the_rule():
    """Confere a função contra os números do manifesto, sem rótulos fixos por modelo.

    O `fit_diagnosis` gravado no manifesto pode ter sido gerado por uma regra anterior; por isso o teste
    recalcula o rótulo a partir dos folds e compara com a regra aplicada às médias gravadas.
    """
    checked = 0
    for key, model in _reference_models():
        folds = [f for f in model["folds"] if f["status"] == "evaluated"]
        train_values = [f["train_f1_macro"] for f in folds]
        val_values = [f["f1_macro"] for f in folds]
        train, val = model["train_f1_macro_mean"], model["f1_macro_mean"]
        assert np.mean(train_values) == pytest.approx(train) and np.mean(val_values) == pytest.approx(val), key
        if train - val > FIT_GAP_LIMIT:
            expected = "overfitting"
        elif train < FIT_TRAIN_FLOOR:
            expected = "underfitting"
        else:
            expected = "balanced"
        assert _fit_diagnosis(train_values, val_values) == expected, key
        checked += 1
    assert checked


def test_cross_validation_records_the_same_label_as_the_function():
    """O rótulo gravado por `cross_validate_grouped` é o da função, sobre os mesmos folds."""
    rng = np.random.default_rng(0)
    classes = ("NEUTRAL", "APPROACH", "RETREAT", "HOLD")
    windows = [SimpleNamespace(participant_id=f"p{p}", label=label,
                               features=tuple(rng.normal(size=len(FEATURE_NAMES))))
               for p in range(4) for label in classes for _ in range(6)]
    candidates = {"constante": DummyClassifier(strategy="most_frequent"),
                  "memorizador": KNeighborsClassifier(n_neighbors=1)}
    cv = cross_validate_grouped(windows, group_attr="participant_id", candidates=candidates)
    assert cv["status"] == "evaluated"
    for name, model in cv["models"].items():
        folds = [f for f in model["folds"] if f["status"] == "evaluated"]
        expected = _fit_diagnosis([f["train_f1_macro"] for f in folds], [f["f1_macro"] for f in folds])
        assert model["fit_diagnosis"] == expected, name
    # Prever sempre a mesma classe não ajusta nem o treino; 1-NN sobre ruído decora o treino.
    assert cv["models"]["constante"]["fit_diagnosis"] == "underfitting"
    assert cv["models"]["memorizador"]["fit_diagnosis"] == "overfitting"


def test_generated_notebook_text_cites_current_thresholds(monkeypatch):
    text = _fit_rule_text()
    assert "0,10" in text and "0,75" in text and "0,60" not in text
    assert "sobreajuste" in text and "subajuste" in text
    # O texto lê as constantes, então acompanha uma mudança de limiar.
    monkeypatch.setattr(validation, "FIT_TRAIN_FLOOR", 0.8)
    assert "0,80" in _fit_rule_text()
    # E é esse texto que entra na seção de ajuste do notebook gerado.
    source = inspect.getsource(build_notebook)
    assert "_fit_rule_text()" in source and "0,60" not in source
