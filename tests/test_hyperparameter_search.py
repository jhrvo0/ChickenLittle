"""Busca de hiperparâmetros: perfis de grade, profundidade sem limite, bordas da grade e desempate.

Os testes usam grades minúsculas (injetadas com monkeypatch) ou uma CV simulada: a grade completa
leva minutos e roda só no experimento de referência.
"""
from __future__ import annotations

from dataclasses import replace
import json
from pathlib import Path

import pytest

from ml import experiment, validation
from ml.collection.synthetic import generate_synthetic_corpus
from ml.preprocessing.windowing import load_raw_records_from_path, preprocess_records
from ml.training.models import TrainingConfig, build_candidate_models
from ml.training.splitter import split_windows_grouped, windows_to_xy
from ml.validation import (CATEGORICAL_PARAMS, COMPACT_SEARCH_SPACES, NATURAL_FLOORS, SEARCH_PROFILES, SEARCH_SPACES,
                           _boundary_hits, search_hyperparameters)

ROOT = Path(__file__).resolve().parents[1]
FAST = TrainingConfig(rf_n_estimators=3, mlp_max_iter=80, ada_n_estimators=5, include_extended_candidates=True)
# Grade minúscula com profundidade sem limite (None): exercita o caminho real sem o custo da completa.
TINY = {"decision_tree": {"dt_max_depth": [3, None], "dt_min_samples_leaf": [1, 3]},
        "random_forest": {"rf_n_estimators": [3], "rf_max_depth": [4, None], "rf_min_samples_leaf": [2]},
        "knn": {"knn_n_neighbors": [1, 3], "knn_weights": ["uniform", "distance"]}}


@pytest.fixture(scope="module")
def corpus(tmp_path_factory):
    root = tmp_path_factory.mktemp("busca")
    generate_synthetic_corpus(root / "raw", n_participants=5, sessions_per_participant=1, write_csv=False)
    windows = preprocess_records(load_raw_records_from_path(root / "raw"))
    return root, split_windows_grouped(windows, seed=42)


@pytest.fixture
def tiny(monkeypatch):
    monkeypatch.setitem(validation.SEARCH_PROFILES, "tiny", TINY)
    return "tiny"


def _spy_groups(monkeypatch, seen):
    """Intercepta a CV chamada pela busca e anota os participantes de cada chamada e de cada fold."""
    original = validation.cross_validate_grouped

    def spy(windows, *args, **kwargs):
        seen.append({w.participant_id for w in windows})
        result = original(windows, *args, **kwargs)
        seen.extend(set(f["train_groups"]) | set(f["validation_groups"])
                    for model in result["models"].values() for f in model["folds"])
        return result

    monkeypatch.setattr(validation, "cross_validate_grouped", spy)


def _fake_cv(score):
    """CV simulada: F1 e diferença treino-validação calculados da configuração, sem treinar nada."""
    def cross_validate(windows, cfg, *, group_attr, candidates):
        name = next(iter(candidates))
        f1, gap = score(cfg)
        return {"status": "evaluated", "models": {name: {"f1_macro_mean": f1, "f1_macro_std": 0.0,
                                                        "train_f1_macro_mean": f1 + gap, "generalization_gap": gap}}}
    return cross_validate


def _trial(f1, **params):
    return {"params": params, "status": "evaluated" if f1 is not None else "incomplete",
            "cv_f1_macro": f1, "generalization_gap": 0.0}


# ---------------------------------------------------------------- modelos e TrainingConfig

def test_ada_base_depth_reaches_the_base_estimator(corpus):
    _, split = corpus
    assert build_candidate_models(FAST)["adaboost"].estimator.max_depth == 1        # padrão: toco
    model = build_candidate_models(replace(FAST, ada_base_depth=3))["adaboost"]
    assert model.estimator.max_depth == 3
    X, y = windows_to_xy(split.train + split.val, FAST.class_names)
    model.fit(X, y)
    depths = [tree.get_depth() for tree in model.estimators_]
    assert depths and 1 < max(depths) <= 3


def test_unlimited_depth_round_trips_through_json():
    cfg = TrainingConfig(dt_max_depth=None, rf_max_depth=None, ada_base_depth=2, mlp_hidden_layers=(64, 32))
    data = json.loads(json.dumps(cfg.to_dict(), allow_nan=False))
    assert data["dt_max_depth"] is None and data["rf_max_depth"] is None and data["ada_base_depth"] == 2
    assert TrainingConfig.from_dict(data) == cfg
    models = build_candidate_models(cfg)
    assert models["decision_tree"].max_depth is None and models["random_forest"].max_depth is None
    # Configuração gravada antes do campo novo: o AdaBoost volta ao toco.
    old = {k: v for k, v in data.items() if k != "ada_base_depth"}
    assert TrainingConfig.from_dict(old).ada_base_depth == 1


# ---------------------------------------------------------------- busca real com None, JSON e MLflow

def test_search_with_unlimited_depth_serializes_and_logs_to_mlflow(corpus, tiny, tmp_path):
    mlflow = pytest.importorskip("mlflow")
    from ml.tracking import log_hyperparameter_search
    _, split = corpus
    cfg, result = search_hyperparameters(split.train + split.val, FAST, "participant_id", profile=tiny)
    assert result["status"] == "evaluated" and result["profile"] == "tiny" and set(result["models"]) == set(TINY)
    loaded = json.loads(json.dumps(result, allow_nan=False))
    tree = loaded["models"]["decision_tree"]
    assert tree["search_space"] == {"dt_max_depth": [3, None], "dt_min_samples_leaf": [1, 3]}
    assert [t["params"]["dt_max_depth"] for t in tree["trials"]] == [3, 3, None, None]
    assert cfg.dt_max_depth == tree["best_params"]["dt_max_depth"]
    assert cfg.rf_max_depth == loaded["models"]["random_forest"]["best_params"]["rf_max_depth"]
    for family in loaded["models"].values():
        assert isinstance(family["boundary_hits"], list)
        # O Grid Search avalia a grade inteira: toda borda tem a combinação vizinha avaliada.
        assert all(hit["gain_vs_neighbor"] is not None for hit in family["boundary_hits"])

    uri = "sqlite:///" + (tmp_path / "tracking.db").as_posix()
    manifest = {"cohort": "synthetic", "dataset_sha256": "0" * 64, "experiment_id": "busca-teste", "seed": 42,
                "hyperparameter_search": result, "tuning": {"status": "not_requested", "trials": []}}
    assert log_hyperparameter_search(uri, "busca-teste", manifest)["status"] == "logged"
    # Manifesto anterior aos perfis, sem o campo "profile": registrado sem ele, sem erro (uma família basta).
    old = {**manifest, "hyperparameter_search": {**{k: v for k, v in result.items() if k != "profile"},
                                                   "models": {"decision_tree": result["models"]["decision_tree"]}}}
    assert log_hyperparameter_search(uri, "busca-teste-antigo", old)["status"] == "logged"

    client = mlflow.MlflowClient(tracking_uri=uri)

    def runs(name):
        found = client.search_runs([client.get_experiment_by_name(name).experiment_id])
        parents = [r for r in found if "mlflow.parentRunId" not in r.data.tags]
        assert len(parents) == 1
        return parents[0], [r for r in found if "mlflow.parentRunId" in r.data.tags]

    parent, children = runs("busca-teste")
    assert parent.data.params["profile"] == "tiny"
    assert len(children) == sum(len(f["trials"]) for f in result["models"].values())
    by_model = lambda model, param: {r.data.params[param] for r in children if r.data.tags["model"] == model}
    assert by_model("decision_tree", "dt_max_depth") == {"3", "None"}
    assert by_model("random_forest", "rf_max_depth") == {"4", "None"}
    legacy, _ = runs("busca-teste-antigo")
    assert "profile" not in legacy.data.params and legacy.data.params["method"] == "grid"


# ---------------------------------------------------------------- boundary_hits (função pura)

def test_boundary_hits_mark_edges_natural_limits_and_neighbor_gain():
    space = {"dt_max_depth": [3, 9, None], "dt_min_samples_leaf": [1, 3, 5]}
    trials = [_trial(0.70, dt_max_depth=9, dt_min_samples_leaf=1),
              _trial(0.75, dt_max_depth=None, dt_min_samples_leaf=1),
              _trial(0.72, dt_max_depth=None, dt_min_samples_leaf=3)]
    hits = {h["param"]: h for h in _boundary_hits(space, trials, trials[1])}
    # Sem limite de profundidade é a última da lista e um limite natural: não há o que ampliar.
    assert hits["dt_max_depth"] == {"param": "dt_max_depth", "value": None, "edge": "last", "natural_floor": True,
                                    "expandable": False, "note": NATURAL_FLOORS["dt_max_depth"][None],
                                    "gain_vs_neighbor": pytest.approx(0.05)}
    assert hits["dt_min_samples_leaf"] == {"param": "dt_min_samples_leaf", "value": 1, "edge": "first",
                                           "natural_floor": True, "expandable": False,
                                           "note": NATURAL_FLOORS["dt_min_samples_leaf"][1],
                                           "gain_vs_neighbor": pytest.approx(0.03)}


def test_adaboost_learning_rate_of_one_is_the_ceiling_of_the_method():
    # A grade completa vai só até a taxa 1,0, o AdaBoost original: vencedor ali não pede grade maior.
    assert max(SEARCH_SPACES["adaboost"]["ada_learning_rate"]) == 1.0
    space = {"ada_learning_rate": [0.5, 1.0], "ada_base_depth": [1, 2, 3]}
    trials = [_trial(0.92, ada_learning_rate=0.5, ada_base_depth=2), _trial(0.96, ada_learning_rate=1.0, ada_base_depth=2)]
    assert _boundary_hits(space, trials, trials[1]) == [
        {"param": "ada_learning_rate", "value": 1.0, "edge": "last", "natural_floor": True, "expandable": False,
         "note": NATURAL_FLOORS["ada_learning_rate"][1.0], "gain_vs_neighbor": pytest.approx(0.04)}]


def test_boundary_hits_flag_expandable_edges_and_ignore_categorical_and_middle_values():
    space = {"knn_n_neighbors": [3, 5, 7], "knn_weights": ["uniform", "distance"]}
    trials = [_trial(0.80, knn_n_neighbors=3, knn_weights="distance"),
              _trial(0.78, knn_n_neighbors=5, knn_weights="distance")]
    # "distance" é o último valor de knn_weights, mas pesos não têm ordem: não entra.
    assert "knn_weights" in CATEGORICAL_PARAMS
    assert _boundary_hits(space, trials, trials[0]) == [
        {"param": "knn_n_neighbors", "value": 3, "edge": "first", "natural_floor": False, "expandable": True,
         "note": None, "gain_vs_neighbor": pytest.approx(0.02)}]
    # Valor do meio não é borda; parâmetro com um único valor também não.
    assert _boundary_hits({"knn_n_neighbors": [3, 5, 7], "knn_weights": ["distance"]}, trials, trials[1]) == []


def test_boundary_hits_compare_layer_tuples_and_leave_gain_empty_without_the_neighbor():
    space = {"mlp_hidden_layers": [(16,), (32, 16), (64, 32)], "mlp_alpha": [1e-3, 1e-2]}
    trials = [_trial(0.81, mlp_hidden_layers=[64, 32], mlp_alpha=1e-2),
              _trial(None, mlp_hidden_layers=[32, 16], mlp_alpha=1e-2)]    # vizinha sem avaliação completa
    hits = {h["param"]: h for h in _boundary_hits(space, trials, trials[0])}
    assert hits["mlp_hidden_layers"]["value"] == [64, 32] and hits["mlp_hidden_layers"]["edge"] == "last"
    # 64×32 é a maior rede que cabe na flash da ESP32: borda, mas limite natural (não dá para ampliar).
    assert not hits["mlp_hidden_layers"]["expandable"] and hits["mlp_hidden_layers"]["natural_floor"]
    assert hits["mlp_hidden_layers"]["gain_vs_neighbor"] is None
    # Random Search: a vizinha (alpha 1e-3) não foi sorteada.
    assert hits["mlp_alpha"]["edge"] == "last" and hits["mlp_alpha"]["gain_vs_neighbor"] is None


# ---------------------------------------------------------------- isolamento do teste reservado

def test_search_sees_only_development_groups(corpus, tiny, monkeypatch):
    _, split = corpus
    assert split.strategy == "by_participant"
    seen = []
    _spy_groups(monkeypatch, seen)
    search_hyperparameters(split.train + split.val, FAST, "participant_id", profile=tiny)
    development = set(split.train_groups) | set(split.val_groups)
    assert len(seen) > 1 and all(groups <= development for groups in seen)
    assert not set().union(*seen) & set(split.test_groups)


# ---------------------------------------------------------------- perfis

def test_compact_profile_is_a_subset_of_the_full_grid():
    assert SEARCH_PROFILES["full"] is SEARCH_SPACES and SEARCH_PROFILES["compact"] is COMPACT_SEARCH_SPACES
    for family, space in COMPACT_SEARCH_SPACES.items():
        assert family in SEARCH_SPACES and set(space) <= set(SEARCH_SPACES[family]), family
        for param, values in space.items():
            full = SEARCH_SPACES[family][param]
            assert all(v in full for v in values), (family, param)
            assert [full.index(v) for v in values] == sorted(full.index(v) for v in values), (family, param)
    fields = set(TrainingConfig.__dataclass_fields__)
    for space in (*SEARCH_SPACES.values(), *COMPACT_SEARCH_SPACES.values()):
        assert set(space) <= fields


def test_full_grid_lists_are_increasing_with_none_last():
    """O desempate pela ordem da grade só favorece o modelo mais simples se as listas crescem."""
    for family, space in SEARCH_SPACES.items():
        for param, values in space.items():
            if param in CATEGORICAL_PARAMS:
                continue
            finite = [v for v in values if v is not None]
            assert values[:len(finite)] == finite and finite == sorted(finite), (family, param)


def test_unknown_profile_raises_value_error():
    with pytest.raises(ValueError, match="Perfil de busca desconhecido"):
        search_hyperparameters([], FAST, "participant_id", profile="enorme")


def test_experiment_records_the_profile_and_keeps_the_test_out_of_the_search(corpus, monkeypatch, tmp_path):
    root, _ = corpus
    # As figuras da EDA dominam o tempo da execução e não dizem nada sobre a busca.
    monkeypatch.setattr(experiment, "generate_eda", lambda *args, **kwargs: {"status": "not_requested"})
    monkeypatch.setitem(validation.SEARCH_PROFILES, "compact", {"decision_tree": TINY["decision_tree"]})
    seen = []
    _spy_groups(monkeypatch, seen)
    out = experiment.run_experiment(root / "raw", cohort="synthetic", output_root=tmp_path / "runs",
                                    training_config=TrainingConfig(rf_n_estimators=3, mlp_max_iter=80),
                                    search="grid", search_profile="compact")
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    search = manifest["hyperparameter_search"]
    assert search["status"] == "evaluated" and search["profile"] == "compact"
    tree = search["models"]["decision_tree"]
    assert tree["search_space"] == {"dt_max_depth": [3, None], "dt_min_samples_leaf": [1, 3]}
    assert isinstance(tree["boundary_hits"], list) and tree["evaluated_combinations"] == 4
    assert manifest["training"]["dt_max_depth"] == tree["best_params"]["dt_max_depth"]
    assert seen and not set().union(*seen) & set(manifest["split"]["test_groups"])


def test_cli_passes_the_search_profile(monkeypatch):
    calls = []
    monkeypatch.setattr(experiment, "run_experiment", lambda *args, **kwargs: calls.append(kwargs) or Path("."))
    base = ["--raw-dir", "x", "--cohort", "synthetic", "--search", "grid"]
    assert experiment.main(base) == 0 and experiment.main(base + ["--search-profile", "compact"]) == 0
    assert [c["search_profile"] for c in calls] == ["full", "compact"]
    with pytest.raises(SystemExit):
        experiment.main(base + ["--search-profile", "enorme"])


def test_scheduled_retraining_uses_the_compact_profile():
    dag = (ROOT / "ops/mlops/dags/motionlab_experiment.py").read_text(encoding="utf-8")
    assert 'search="grid", search_profile="compact"' in dag


# ---------------------------------------------------------------- desempate

def test_ties_go_to_the_smaller_gap_and_then_to_the_first_combination_of_the_grid(monkeypatch):
    monkeypatch.setitem(validation.SEARCH_PROFILES, "tiny",
                        {"decision_tree": {"dt_max_depth": [12, 16, None], "dt_min_samples_leaf": [1, 3]}})
    # Mesmo F1 e mesma diferença em tudo: vence a primeira combinação da grade, a árvore mais rasa.
    monkeypatch.setattr(validation, "cross_validate_grouped", _fake_cv(lambda cfg: (0.9, 0.05)))
    cfg, result = search_hyperparameters([], FAST, "participant_id", profile="tiny")
    tree = result["models"]["decision_tree"]
    assert tree["best_params"] == {"dt_max_depth": 12, "dt_min_samples_leaf": 1}
    assert (cfg.dt_max_depth, cfg.dt_min_samples_leaf) == (12, 1)
    hits = {h["param"]: h for h in tree["boundary_hits"]}
    assert hits["dt_max_depth"]["edge"] == "first" and hits["dt_max_depth"]["expandable"]
    assert hits["dt_max_depth"]["gain_vs_neighbor"] == 0.0 and hits["dt_min_samples_leaf"]["natural_floor"]

    # Mesmo F1, diferença menor numa combinação do fim da grade: a diferença desempata antes da ordem.
    monkeypatch.setattr(validation, "cross_validate_grouped", _fake_cv(
        lambda cfg: (0.9, 0.01 if (cfg.dt_max_depth, cfg.dt_min_samples_leaf) == (None, 3) else 0.05)))
    _, result = search_hyperparameters([], FAST, "participant_id", profile="tiny")
    assert result["models"]["decision_tree"]["best_params"] == {"dt_max_depth": None, "dt_min_samples_leaf": 3}

    # F1 maior vence qualquer diferença.
    monkeypatch.setattr(validation, "cross_validate_grouped", _fake_cv(
        lambda cfg: (0.91, 0.30) if cfg.dt_max_depth == 16 and cfg.dt_min_samples_leaf == 3 else (0.9, 0.0)))
    _, result = search_hyperparameters([], FAST, "participant_id", profile="tiny")
    assert result["models"]["decision_tree"]["best_params"] == {"dt_max_depth": 16, "dt_min_samples_leaf": 3}

    # Random Search: as combinações sorteadas são avaliadas na ordem da grade, com o mesmo desempate.
    monkeypatch.setattr(validation, "cross_validate_grouped", _fake_cv(lambda cfg: (0.9, 0.05)))
    _, result = search_hyperparameters([], FAST, "participant_id", method="random", n_iter=3, profile="tiny")
    order = [(depth, leaf) for depth in (12, 16, None) for leaf in (1, 3)]
    trials = result["models"]["decision_tree"]["trials"]
    positions = [order.index((t["params"]["dt_max_depth"], t["params"]["dt_min_samples_leaf"])) for t in trials]
    assert len(positions) == 3 and positions == sorted(positions)
    assert result["models"]["decision_tree"]["best_params"] == trials[0]["params"]


def test_mlp_search_keeps_only_networks_that_fit_the_board(tmp_path):
    from ml.collection.synthetic import generate_synthetic_corpus
    from ml.preprocessing.windowing import load_raw_records_from_path, preprocess_records
    from ml.training.models import EMBEDDED_FLASH_BUDGET_BYTES, TrainingConfig, mlp_flash_bytes
    from ml.validation import search_hyperparameters

    assert mlp_flash_bytes((64, 32)) == 12008 and mlp_flash_bytes((128, 64)) > EMBEDDED_FLASH_BUDGET_BYTES
    generate_synthetic_corpus(tmp_path, n_participants=4, sessions_per_participant=1, seed=5, write_csv=False)
    windows = preprocess_records(load_raw_records_from_path(tmp_path))
    cfg, result = search_hyperparameters(windows, TrainingConfig(), "participant_id", models=["mlp_compact"])
    family = result["models"]["mlp_compact"]
    assert mlp_flash_bytes(cfg.mlp_hidden_layers) <= EMBEDDED_FLASH_BUDGET_BYTES
    assert all(o["estimated_flash_bytes"] > EMBEDDED_FLASH_BUDGET_BYTES for o in family["over_embedded_budget"])
    assert {tuple(o["params"]["mlp_hidden_layers"]) for o in family["over_embedded_budget"]} == {(128, 64)}
