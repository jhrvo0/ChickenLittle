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
