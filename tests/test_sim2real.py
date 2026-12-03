"""Comparativo simulado × real × misto: protocolo leave-one-real-participant-out."""
from ml.collection.synthetic import generate_synthetic_corpus
from ml.preprocessing.windowing import load_raw_records_from_path, preprocess_records
from ml.sim2real import REGIMES, compare_sources
from ml.training.models import TrainingConfig


def _windows(tmp_path, name, participants, seed):
    folder = tmp_path / name
    generate_synthetic_corpus(folder, n_participants=participants, sessions_per_participant=1, seed=seed, write_csv=False)
    return preprocess_records(load_raw_records_from_path(folder))


def test_held_out_person_never_trains_and_every_regime_is_scored(tmp_path):
    real = _windows(tmp_path, "real", 3, 7)
    sim = _windows(tmp_path, "sim", 2, 8)
    sim = [w for w in sim if w.participant_id in ("sim_p01", "sim_p02")]
    # Mesmo gerador, mas ids distintos entre "real" e "simulado" para o teste.
    real = [w.__class__(**{**w.__dict__, "participant_id": "r" + w.participant_id}) for w in real]
    result = compare_sources(real, sim, TrainingConfig(include_extended_candidates=True, include_learned_baseline=True),
                             n_resamples=50)
    assert [f["held_out"] for f in result["folds"]] == sorted({w.participant_id for w in real})
    n_real = len(real)
    for fold in result["folds"]:
        assert fold["regimes"]["real"]["train_windows"] == n_real - fold["test_windows"]
        assert fold["regimes"]["simulado"]["train_windows"] == len(sim)
        assert fold["regimes"]["misto"]["train_windows"] == len(sim) + n_real - fold["test_windows"]
    for regime in REGIMES:
        mlp = result["summary"][regime]["mlp_compact"]
        assert mlp["valid_folds"] == 3 and 0.0 <= mlp["f1_macro_mean"] <= 1.0
        low, high = mlp["pooled_f1_macro_ci95"]
        assert low <= mlp["pooled_f1_macro"] <= high


def test_nested_tuning_chooses_hyperparameters_without_the_held_out_person(tmp_path, monkeypatch):
    """Com --tune, cada rodada escolhe os hiperparâmetros só com o treino dela (grade reduzida no teste)."""
    import ml.validation as validation

    small = {"logistic_regression_baseline": {"lr_c": [1.0, 10.0]}, "decision_tree": {"dt_max_depth": [3, 5]},
             "random_forest": {"rf_n_estimators": [10]}, "mlp_compact": {"mlp_hidden_layers": [(16,)]},
             "knn": {"knn_n_neighbors": [3, 5]}, "adaboost": {"ada_n_estimators": [25]}}
    monkeypatch.setitem(validation.SEARCH_PROFILES, "compact", small)
    real = _windows(tmp_path, "real", 3, 7)
    real = [w.__class__(**{**w.__dict__, "participant_id": "r" + w.participant_id}) for w in real]
    sim = _windows(tmp_path, "sim", 3, 8)
    result = compare_sources(real, sim, TrainingConfig(include_extended_candidates=True, include_learned_baseline=True),
                             n_resamples=20, tune_profile="compact")
    assert result["hyperparameter_selection"] == "nested_grid_search_per_fold_and_regime"
    for fold in result["folds"]:
        for regime in REGIMES:
            chosen = fold["regimes"][regime]["hyperparameters"]
            assert chosen["decision_tree"]["dt_max_depth"] in (3, 5) and chosen["knn"]["knn_n_neighbors"] in (3, 5)
