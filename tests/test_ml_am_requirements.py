"""Requisitos da disciplina de Aprendizado de Máquina: modelos, busca de hiperparâmetros,
diagnóstico de ajuste, MLflow e Compose único (docs/aprendizado_maquina.md)."""
from __future__ import annotations

from dataclasses import replace
import json
from pathlib import Path

import pytest
from sklearn.ensemble import AdaBoostClassifier

from ml.collection.synthetic import generate_synthetic_corpus
from ml.experiment import run_experiment
from ml.preprocessing.windowing import load_raw_records_from_path, preprocess_records
from ml.training.models import TrainingConfig, build_candidate_models
from ml.training.splitter import split_windows_grouped
from ml.training.trainer import select_best_embeddable_bundle, train_candidate_models
from ml.validation import COMPACT_SEARCH_SPACES, SEARCH_PROFILES, cross_validate_grouped, search_hyperparameters

ROOT = Path(__file__).resolve().parents[1]
FAST = TrainingConfig(rf_n_estimators=3, mlp_max_iter=80, ada_n_estimators=5, include_extended_candidates=True)
# Grade minúscula para o teste que roda o experimento inteiro: até a do perfil compacto tem AdaBoost com
# 200 estimadores, e o vencedor ainda é treinado e avaliado depois da busca.
FAST_SEARCH = {
    "decision_tree": {"dt_max_depth": [3, None], "dt_min_samples_leaf": [1, 3]},
    "random_forest": {"rf_n_estimators": [3], "rf_max_depth": [4, None], "rf_min_samples_leaf": [1, 2]},
    "mlp_compact": {"mlp_hidden_layers": [(16,), (16, 8)], "mlp_alpha": [1e-3]},
    "knn": {"knn_n_neighbors": [1, 3], "knn_weights": ["uniform", "distance"]},
    "adaboost": {"ada_n_estimators": [5, 10], "ada_learning_rate": [0.5, 1.0], "ada_base_depth": [1, 2]},
}


@pytest.fixture(scope="module")
def development(tmp_path_factory):
    root = tmp_path_factory.mktemp("am")
    generate_synthetic_corpus(root / "raw", n_participants=5, sessions_per_participant=1, write_csv=False)
    windows = preprocess_records(load_raw_records_from_path(root / "raw"))
    split = split_windows_grouped(windows, seed=42)
    return root, windows, split.train + split.val


def test_default_candidates_are_unchanged():
    assert set(build_candidate_models(TrainingConfig())) == {"rule_baseline", "decision_tree", "random_forest", "mlp_compact"}


def test_extended_candidates_add_knn_and_adaboost():
    models = build_candidate_models(FAST)
    assert {"knn", "adaboost"} <= set(models)
    assert models["knn"].named_steps["scaler"] is not None  # KNN exige padronização
    assert isinstance(models["adaboost"], AdaBoostClassifier)


def test_extended_models_are_compared_but_never_exported(development):
    _, windows, _ = development
    bundles, _ = train_candidate_models(windows, FAST)
    assert {"knn", "adaboost"} <= set(bundles)
    assert select_best_embeddable_bundle(bundles).model_name in ("decision_tree", "random_forest", "mlp_compact")


def test_cross_validation_reports_train_score_gap_and_diagnosis(development):
    _, _, dev = development
    cv = cross_validate_grouped(dev, FAST, group_attr="participant_id")
    for name, model in cv["models"].items():
        assert model["train_f1_macro_mean"] is not None, name
        assert model["generalization_gap"] == pytest.approx(model["train_f1_macro_mean"] - model["f1_macro_mean"])
        assert model["fit_diagnosis"] in ("overfitting", "underfitting", "balanced")
        assert all("train_f1_macro" in f for f in model["folds"] if f["status"] == "evaluated")


@pytest.mark.parametrize("method", ["grid", "random"])
def test_search_uses_development_groups_and_applies_best_params(development, method):
    _, _, dev = development
    cfg, result = search_hyperparameters(dev, FAST, "participant_id", method=method, n_iter=2,
                                         models=["decision_tree", "knn"], profile="compact")
    assert result["status"] == "evaluated" and result["scope"] == "development_only" and result["method"] == method
    tree = result["models"]["decision_tree"]
    expected = 2 if method == "random" else len(COMPACT_SEARCH_SPACES["decision_tree"]["dt_max_depth"]) * len(COMPACT_SEARCH_SPACES["decision_tree"]["dt_min_samples_leaf"])
    assert tree["evaluated_combinations"] == expected
    assert cfg.dt_max_depth == tree["best_params"]["dt_max_depth"]
    assert cfg.knn_n_neighbors == result["models"]["knn"]["best_params"]["knn_n_neighbors"]
    best = max(t["cv_f1_macro"] for t in tree["trials"] if t["cv_f1_macro"] is not None)
    assert tree["best_cv_f1_macro"] == best


def test_search_skips_extended_models_unless_enabled(development):
    _, _, dev = development
    _, result = search_hyperparameters(dev, replace(FAST, include_extended_candidates=False), "participant_id",
                                       method="random", n_iter=1, models=["decision_tree", "knn", "adaboost"])
    assert set(result["models"]) == {"decision_tree"}


def test_experiment_records_search_and_logs_separate_mlflow_experiment(development, tmp_path, monkeypatch):
    mlflow = pytest.importorskip("mlflow")
    pytest.importorskip("matplotlib")
    root, _, _ = development
    uri = "sqlite:///" + (tmp_path / "tracking.db").as_posix()
    monkeypatch.setitem(SEARCH_PROFILES, "teste", FAST_SEARCH)
    out = run_experiment(root / "raw", cohort="synthetic", output_root=tmp_path / "runs",
                         training_config=FAST, search="random", search_profile="teste", tracking_uri=uri)
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["hyperparameter_search"]["status"] == "evaluated"
    assert manifest["tracking"]["hyperparameter_search"]["status"] == "logged"
    # O dashboard mostra a busca a partir do resumo das avaliações da API.
    from ml.inference_api import evaluation_summary
    assert evaluation_summary(tmp_path / "runs")["synthetic"]["hyperparameter_search"] == manifest["hyperparameter_search"]
    client = mlflow.MlflowClient(tracking_uri=uri)
    search = client.get_experiment_by_name("MotionLab-synthetic-hiperparametros")
    runs = client.search_runs([search.experiment_id])
    trials = sum(len(m["trials"]) for m in manifest["hyperparameter_search"]["models"].values())
    assert len(runs) == trials + 1  # um pai e um filho por combinação
    main = client.get_experiment_by_name("MotionLab-synthetic")
    names = {r.data.tags["mlflow.runName"] for r in client.search_runs([main.experiment_id])}
    assert {"knn", "adaboost"} <= names and "rule_baseline" not in names
    # Três experimentos: baseline, comparação de modelos e otimização de hiperparâmetros.
    baseline = client.get_experiment_by_name("MotionLab-synthetic-baseline")
    assert "rule_baseline" in {r.data.tags["mlflow.runName"] for r in client.search_runs([baseline.experiment_id])}
    assert manifest["tracking"]["registry"]["alias"] == "synthetic_selecionado"


def test_learned_baseline_is_tuned_only_when_enabled(development):
    _, _, dev = development
    cfg, result = search_hyperparameters(dev, replace(FAST, include_learned_baseline=True), "participant_id",
                                         method="random", n_iter=2, models=["logistic_regression_baseline"])
    family = result["models"]["logistic_regression_baseline"]
    assert family["evaluated_combinations"] == 2 and cfg.lr_c == family["best_params"]["lr_c"]
    _, skipped = search_hyperparameters(dev, FAST, "participant_id", method="random", n_iter=1,
                                        models=["logistic_regression_baseline", "decision_tree"])
    assert set(skipped["models"]) == {"decision_tree"}


def test_linear_baseline_has_its_own_memory_estimate():
    from ml.evaluation.metrics import estimate_esp32_memory
    model = build_candidate_models(replace(FAST, include_learned_baseline=True))["logistic_regression_baseline"]
    X = [[5.0 if i == c else 0.0 for i in range(11)] for c in range(4)] * 3
    model.fit(X, [0, 1, 2, 3] * 3)
    # 4 classes × 11 coeficientes + 4 interceptos + média e desvio das 11 features, em float32.
    assert estimate_esp32_memory(model)["estimated_esp32_flash_bytes"] == (4 * 11 + 4 + 2 * 11) * 4


def test_knn_memory_estimate_counts_the_stored_training_set():
    from ml.evaluation.metrics import estimate_esp32_memory
    model = build_candidate_models(replace(FAST, knn_n_neighbors=3))["knn"]
    X = [[float(i + c) for i in range(11)] for c in range(4)] * 6     # 24 exemplos
    model.fit(X, [0, 1, 2, 3] * 6)
    # 24 exemplos × 11 features em float32, 1 byte de rótulo por exemplo e os parâmetros do scaler.
    assert estimate_esp32_memory(model)["estimated_esp32_flash_bytes"] == 24 * 11 * 4 + 24 + 2 * 11 * 4


def test_root_compose_runs_whole_stack_with_one_command():
    text = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    assert "docker compose up --build" in text and "- ops/mlops/compose.yaml" in text
    stack = (ROOT / "ops/mlops/compose.yaml").read_text(encoding="utf-8")
    for service in ("mqtt:", "postgres:", "ingest:", "mlflow:", "airflow:", "airflow-ui:", "api:", "dashboard:", "publisher:", "device:"):
        assert f"\n  {service}" in stack, service
    # Agendador e interface do Airflow sobem com o resto: nenhum serviço fica atrás de um perfil opcional.
    assert "profiles:" not in stack
    # Portas que costumam estar ocupadas podem ser trocadas por variável de ambiente; o padrão não muda.
    for variable, port in (("MOTIONLAB_MQTT_PORT", 1883), ("MOTIONLAB_MLFLOW_PORT", 5000), ("MOTIONLAB_AIRFLOW_PORT", 8080)):
        assert f'"127.0.0.1:${{{variable}:-{port}}}:{port}"' in stack
    assert '"127.0.0.1:8767:8767"' in stack and '"127.0.0.1:8768:8768"' in stack
    # Banco de dados: serviço do Compose usado pela aplicação, pelo Airflow e pelo MLflow, sem porta no host.
    assert "5432:5432" not in stack and "pg-data:/var/lib/postgresql/data" in stack
    assert "postgres:5432/motionlab" in stack and "postgres:5432/airflow" in stack and "postgres:5432/mlflow" in stack
    assert "sqlite" not in stack.lower()
    # O Airflow não usa o `standalone`: se o agendador encerrar, o container sai e o Docker religa todos.
    assert "command: standalone" not in stack and "wait -n;" in stack and 'airflow "$$component" &' in stack
    init = (ROOT / "ops/mlops/postgres-init.sql").read_text(encoding="utf-8")
    assert "CREATE DATABASE airflow;" in init and "CREATE DATABASE mlflow;" in init


def test_airflow_dag_runs_extended_comparison_and_search():
    dag = (ROOT / "ops/mlops/dags/motionlab_experiment.py").read_text(encoding="utf-8")
    assert 'search="grid"' in dag and "include_extended_candidates=True" in dag and "leave_one_out=True" in dag
    assert "include_learned_baseline=True" in dag


def test_cv_uses_stratified_group_kfold_when_classes_span_enough_groups(development):
    _, _, dev = development
    cv = cross_validate_grouped(dev, FAST, group_attr="participant_id")
    assert cv["method"] in ("StratifiedGroupKFold", "GroupKFold")
    for model in cv["models"].values():
        for fold in model["folds"]:
            assert not set(fold["train_groups"]) & set(fold["validation_groups"])


def test_can_stratify_requires_each_class_in_enough_groups():
    import numpy as np
    from ml.validation import _can_stratify
    y = np.array([0, 0, 1, 1, 0, 1])
    groups = np.array(["a", "b", "a", "b", "c", "c"])
    assert _can_stratify(y, groups, 3)
    assert not _can_stratify(np.array([0, 0, 1, 0, 0, 0]), groups, 3)  # classe 1 só no grupo "a"


def test_statistical_comparison_ranks_models_and_corrects_p_values():
    from ml.validation import compare_models_statistically
    folds = lambda values: [{"fold": i, "status": "evaluated", "f1_macro": v} for i, v in enumerate(values)]
    cv = {"method": "LeaveOneGroupOut", "n_splits": 6, "models": {
        "strong": {"valid_folds": 6, "folds": folds([0.90, 0.92, 0.91, 0.93, 0.89, 0.94])},
        "medium": {"valid_folds": 6, "folds": folds([0.80, 0.82, 0.79, 0.85, 0.81, 0.83])},
        "weak": {"valid_folds": 6, "folds": folds([0.50, 0.55, 0.52, 0.51, 0.53, 0.54])},
        "partial": {"valid_folds": 5, "folds": folds([0.99] * 5)},  # fora: não avaliado em todos os folds
    }}
    result = compare_models_statistically(cv)
    assert result["status"] == "evaluated" and result["best_model"] == "strong"
    assert set(result["mean_rank"]) == {"strong", "medium", "weak"}
    assert result["mean_rank"]["strong"] == 1.0 and result["mean_rank"]["weak"] == 3.0
    assert result["friedman"]["p_value"] < 0.05
    holm = {r["model"]: r for r in result["pairwise_vs_best"]}
    assert all(r["p_value_holm"] >= r["p_value"] for r in holm.values())


def test_statistical_comparison_is_pending_with_too_few_folds():
    from ml.validation import compare_models_statistically
    assert compare_models_statistically({"n_splits": 2, "models": {}})["status"] == "pending"


def test_synthetic_sessions_match_firmware_sampling_period():
    import inspect
    from ml.collection.synthetic import generate_synthetic_session
    pinout = (ROOT / "firmware/main/pinout_config.h").read_text(encoding="utf-8")
    assert "DEFAULT_SENSOR_PERIOD_MS   70UL" in pinout
    assert inspect.signature(generate_synthetic_session).parameters["sample_period_ms"].default == 70


def test_demo_publisher_varies_participants():
    source = (ROOT / "ml/mqtt_ingestion.py").read_text(encoding="utf-8")
    assert "participant_bias_cm=variation.uniform" in source and "speed_scale=variation.uniform" in source
