"""Treino com dados reais: exclusões auditáveis de trechos e candidatos que não conseguem ajustar."""
import json

import numpy as np
import pytest
from sklearn.base import BaseEstimator, ClassifierMixin

from ml.experiment import apply_segment_exclusions
from ml.schemas import RawSampleRecord
from ml.validation import cross_validate_grouped


def _records(session, segments):
    out = []
    for seg in segments:
        for i in range(3):
            out.append(RawSampleRecord(participant_id="p01", session_id=session, sample_idx=len(out), ts_ms=70 * (len(out) + 1),
                                       label="NEUTRAL", distance_cm=60.0, valid_ultrasonic=True,
                                       ir_detected=False, capture_segment=seg))
    return out


def test_exclusions_drop_only_the_listed_segments_and_are_reported(tmp_path):
    records = _records("s1", [1, 2, 3])
    (tmp_path / "exclusions.json").write_text(json.dumps({"segments": [
        {"session_id": "s1", "capture_segment": 2, "reason": "mão no trecho errado"}]}), encoding="utf-8")
    kept, applied = apply_segment_exclusions(records, tmp_path)
    assert {r.capture_segment for r in kept} == {1, 3}
    assert applied == [{"session_id": "s1", "capture_segment": 2, "samples": 3, "reason": "mão no trecho errado"}]


def test_exclusions_without_file_change_nothing(tmp_path):
    records = _records("s1", [1])
    assert apply_segment_exclusions(records, tmp_path) == (records, [])


@pytest.mark.parametrize("entry, message", [
    ({"session_id": "s1", "capture_segment": 9, "reason": "x"}, "não casa"),
    ({"session_id": "s1", "capture_segment": 1, "reason": " "}, "sem motivo"),
])
def test_exclusions_must_match_a_segment_and_have_a_reason(tmp_path, entry, message):
    (tmp_path / "exclusions.json").write_text(json.dumps({"segments": [entry]}), encoding="utf-8")
    with pytest.raises(ValueError, match=message):
        apply_segment_exclusions(_records("s1", [1]), tmp_path)


class _NeverFits(BaseEstimator, ClassifierMixin):
    def fit(self, X, y):
        raise ValueError("BaseClassifier in AdaBoostClassifier ensemble is worse than random")


def test_cross_validation_marks_a_model_that_cannot_fit_instead_of_crashing(tmp_path):
    from ml.training.models import TrainingConfig, build_candidate_models
    from ml.collection.synthetic import generate_synthetic_corpus
    from ml.preprocessing.windowing import load_raw_records_from_path, preprocess_records

    generate_synthetic_corpus(tmp_path, n_participants=5, sessions_per_participant=1, seed=1, write_csv=False)
    windows = preprocess_records(load_raw_records_from_path(tmp_path))
    cfg = TrainingConfig()
    good = build_candidate_models(cfg)["decision_tree"]
    result = cross_validate_grouped(windows, cfg, candidates={"decision_tree": good, "never": _NeverFits()})
    assert result["status"] == "incomplete"
    assert result["models"]["never"]["valid_folds"] == 0
    assert all(f["status"] == "failed" for f in result["models"]["never"]["folds"])
    assert result["models"]["decision_tree"]["valid_folds"] == result["n_splits"]
    assert np.isfinite(result["models"]["decision_tree"]["f1_macro_mean"])


def _gesture_session(approach_valid):
    """Sessão por etapas: 28 amostras de aproximação (válidas ou não) e 142 de segurar válidas."""
    out = []
    for seg, label, n, valid in ((2, "APPROACH", 28, approach_valid), (6, "HOLD", 142, True)):
        for _ in range(n):
            out.append(RawSampleRecord(participant_id="p01", session_id="s1", sample_idx=len(out),
                                       ts_ms=70 * (len(out) + 1) + 1000 * seg, label=label,
                                       distance_cm=20.0 if valid else None, valid_ultrasonic=valid,
                                       ir_detected=False, capture_segment=seg))
    return out


def test_validator_rejects_a_short_gesture_segment_without_echo_even_if_hold_is_fine():
    from ml.collection.validator import validate_session_records

    assert validate_session_records(_gesture_session(True)).valid
    report = validate_session_records(_gesture_session(False))
    assert not report.valid and any("trecho 2" in e for e in report.errors)


def test_csv_keeps_capture_segments_and_old_layout_without_them(tmp_path):
    from ml.collection.collector import SAMPLE_CSV_FIELDS, save_session_csv
    from ml.preprocessing.windowing import load_raw_records_from_path

    records = _gesture_session(True)
    path = save_session_csv(records, tmp_path / "s.csv")
    assert [r.capture_segment for r in load_raw_records_from_path(path)] == [r.capture_segment for r in records]
    old = save_session_csv(_records("s2", [None]), tmp_path / "old.csv")
    assert old.read_text(encoding="utf-8").splitlines()[0].split(",") == list(SAMPLE_CSV_FIELDS)


def test_refit_uses_train_plus_validation_and_never_the_test(tmp_path):
    from ml.collection.synthetic import generate_synthetic_corpus
    from ml.experiment import refit_on_development
    from ml.preprocessing.windowing import load_raw_records_from_path, preprocess_records
    from ml.training.models import TrainingConfig
    from ml.training.trainer import train_candidate_models

    generate_synthetic_corpus(tmp_path, n_participants=5, sessions_per_participant=1, seed=3, write_csv=False)
    windows = preprocess_records(load_raw_records_from_path(tmp_path))
    cfg = TrainingConfig()
    bundles, split = train_candidate_models(windows, cfg)
    before = {n: b.training_participants for n, b in bundles.items()}
    info = refit_on_development(bundles, split, cfg)
    dev = sorted(set(split.train_groups) | set(split.val_groups))
    assert info["fit_groups"] == dev and not set(dev) & set(split.test_groups)
    assert set(info["models"]) == set(bundles)
    for name, bundle in bundles.items():
        assert set(before[name]) < set(bundle.training_participants) == set(dev)


def test_participant_exclusion_moves_a_person_to_the_stress_test(tmp_path):
    from ml.collection.collector import save_session_jsonl
    from ml.experiment import load_stress_records

    keep = _records("s1", [1, 2])
    other = [RawSampleRecord(**{**r.to_dict(), "participant_id": "p05", "session_id": "s5"}) for r in _records("s5", [1])]
    save_session_jsonl(keep, tmp_path / "s1.jsonl")
    save_session_jsonl(other, tmp_path / "s5.jsonl")
    (tmp_path / "exclusions.json").write_text(json.dumps({"participants": [
        {"participant_id": "p05", "use": "stress_test", "reason": "objeto parado na zona"}]}), encoding="utf-8")
    kept, applied = apply_segment_exclusions(keep + other, tmp_path)
    assert {r.participant_id for r in kept} == {"p01"}
    assert applied == [{"participant_id": "p05", "samples": len(other), "reason": "objeto parado na zona", "use": "stress_test"}]
    stress, entries = load_stress_records(tmp_path)
    assert {r.participant_id for r in stress} == {"p05"} and entries[0]["use"] == "stress_test"


def test_dashboard_summary_shows_the_versioned_real_experiment(tmp_path):
    """Sem execução real na pasta da stack, a API mostra o experimento real versionado em reports/."""
    from pathlib import Path
    from ml.inference_api import DEFAULT_REFERENCE_RUNS, evaluation_summary

    root = Path(__file__).resolve().parents[1]
    summary = evaluation_summary(tmp_path, {"real": root / DEFAULT_REFERENCE_RUNS["real"]})
    real = summary["real"]
    manifest = json.loads((root / "reports/experimento_real/manifest.json").read_text(encoding="utf-8"))
    assert real["status"] == "evaluated" and real["source"] == "versioned_reference"
    assert real["experiment_id"] == manifest["experiment_id"] and real["software_only"] is False
    assert real["selected_model"] == "mlp_compact" and "mlp_compact" in real["metrics"]
    assert summary["synthetic"]["status"] == "pending"           # as outras origens não herdam nada
    assert evaluation_summary(tmp_path, {})["real"]["status"] == "pending"


def test_versioned_real_predictions_mark_test_person_and_stress():
    """As inferências reais versionadas: a pessoa de teste é nova, o desenvolvimento é visto, a p05 é estresse."""
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    data = json.loads((root / "reports/experimento_real/predictions.json").read_text(encoding="utf-8"))
    manifest = json.loads((root / "reports/experimento_real/manifest.json").read_text(encoding="utf-8"))
    assert data["experiment_id"] == manifest["experiment_id"]
    development = set(manifest["split"]["train_groups"]) | set(manifest["split"]["validation_groups"])
    stress = {e["participant_id"] for e in manifest["exclusions"] if e.get("use") == "stress_test"}
    for item in data["items"]:
        assert item["source"] == "ml_reference" and item["input_origin"] == "real" and item["training_cohort"] == "real"
        assert item["seen_in_training"] == (item["participant_id"] in development)
        assert item["stress_test"] == (item["participant_id"] in stress)
        assert len(item["timeline"]["predicted"]) == item["windows"]
    assert {i["participant_id"] for i in data["items"] if not i["seen_in_training"] and not i["stress_test"]} == set(manifest["split"]["test_groups"])


def test_api_serves_reference_predictions_apart_from_the_monitor(tmp_path):
    from pathlib import Path
    from ml.inference_api import InferenceService

    root = Path(__file__).resolve().parents[1]
    service = InferenceService(None, tmp_path, [])
    assert service.reference_predictions() == []
    service.reference_runs = {"real": root / "reports/experimento_real"}
    items = service.reference_predictions()
    assert items and all(i["source"] == "ml_reference" for i in items)


def test_web_server_stays_quiet_when_the_browser_hangs_up(capsys):
    """Aba fechada no meio da resposta não vira traceback no terminal; erros de verdade continuam aparecendo."""
    from terminal.web.server import MotionPetServer

    server = MotionPetServer.__new__(MotionPetServer)            # só o tratamento de erro, sem abrir porta
    try:
        raise BrokenPipeError(32, "Broken pipe")
    except BrokenPipeError:
        server.handle_error(None, ("127.0.0.1", 1))
    assert capsys.readouterr().err == ""
    try:
        raise ValueError("erro real")
    except ValueError:
        server.handle_error(None, ("127.0.0.1", 1))
    assert "ValueError" in capsys.readouterr().err


def test_seed_variation_and_velocity_ablation_report_every_learned_model(tmp_path):
    from ml.collection.synthetic import generate_synthetic_corpus
    from ml.preprocessing.windowing import load_raw_records_from_path, preprocess_records
    from ml.robustness import seed_variation, velocity_ablation
    from ml.training.models import TrainingConfig

    generate_synthetic_corpus(tmp_path / "a", n_participants=3, sessions_per_participant=1, seed=2, write_csv=False)
    generate_synthetic_corpus(tmp_path / "b", n_participants=2, sessions_per_participant=1, seed=4, write_csv=False)
    dev = preprocess_records(load_raw_records_from_path(tmp_path / "a"))
    other = preprocess_records(load_raw_records_from_path(tmp_path / "b"))
    cfg = TrainingConfig()
    seeds = seed_variation(dev, other, cfg, seeds=(0, 1))
    assert seeds["mlp_compact"]["seeds"] == [0, 1] and seeds["mlp_compact"]["min"] <= seeds["mlp_compact"]["max"]
    ablation = velocity_ablation(other, dev, cfg)
    assert ablation["dropped"] == ["v_peak"] and "rule_baseline" not in ablation["models"]
    assert set(ablation["models"]["mlp_compact"]["per_person"]) == {w.participant_id for w in other}
