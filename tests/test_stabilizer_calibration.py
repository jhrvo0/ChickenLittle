"""Estabilizador recalibrado com dados reais: campo novo compatível, minutos gravados e pesos por amostra."""
from __future__ import annotations

import numpy as np

from ml.evaluation.stabilizer import EventStabilizer
from ml.robustness import sample_weights
from ml.schemas import RawSampleRecord, StabilizerConfig, WindowSample
from ml.stabilizer_calibration import CachedProba, recorded_minutes


def _emits(stabilizer, labels, start=0, step=140):
    return [stabilizer.step(label, 0.99, start + i * step).emitted_label for i, label in enumerate(labels)]


def test_default_config_keeps_the_original_behavior():
    assert StabilizerConfig().neutral_reset_windows == 1
    # Uma janela de repouso basta para destravar, como antes do campo novo.
    stab = EventStabilizer(StabilizerConfig(require_neutral_reset=True, cooldown_ms=0, min_consecutive_windows=1))
    assert _emits(stab, ["HOLD", "HOLD", "NEUTRAL", "HOLD"]) == ["HOLD", None, None, "HOLD"]


def test_sustained_rest_is_required_to_rearm():
    cfg = StabilizerConfig(require_neutral_reset=True, cooldown_ms=0, min_consecutive_windows=1, neutral_reset_windows=3)
    stab = EventStabilizer(cfg)
    assert _emits(stab, ["HOLD", "NEUTRAL", "NEUTRAL", "HOLD"]) == ["HOLD", None, None, None]
    assert _emits(stab, ["NEUTRAL", "NEUTRAL", "NEUTRAL", "HOLD"], start=10_000) == [None, None, None, "HOLD"]


def test_without_neutral_reset_a_long_hold_repeats_every_two_cooldowns():
    # O comportamento que gerava os duplicados no segurar de 10 s.
    stab = EventStabilizer(StabilizerConfig(min_consecutive_windows=1, cooldown_ms=700))
    emitted = _emits(stab, ["HOLD"] * 72)              # ~10 s de segurar a 140 ms por janela
    assert emitted.count("HOLD") == 8


def _record(person, segment, ts):
    return RawSampleRecord(participant_id=person, session_id=f"s_{person}", sample_idx=ts, ts_ms=ts, label="NEUTRAL",
                           distance_cm=60.0, valid_ultrasonic=True, ir_detected=False, capture_segment=segment)


def test_recorded_minutes_skip_the_preparation_between_segments():
    records = [_record("p01", 1, 0), _record("p01", 1, 30_000), _record("p01", 2, 600_000), _record("p01", 2, 630_000)]
    assert recorded_minutes(records) == {"p01": 1.0}      # 2 × 30 s, sem os 9,5 min de pausa


def _window(person, label, value):
    return WindowSample(participant_id=person, session_id=f"s_{person}", start_ts_ms=0, end_ts_ms=0, label=label,
                        features=(float(value),) * 11)


def test_sample_weights_balance_classes_and_people_on_the_training_fold():
    windows = [_window("p01", "NEUTRAL", i) for i in range(6)] + [_window("p01", "HOLD", 10)] + \
              [_window("p02", "NEUTRAL", 20), _window("p02", "HOLD", 21)]
    y = np.asarray([0 if w.label == "NEUTRAL" else 3 for w in windows])
    assert sample_weights(windows, y, "none") is None
    by_class = sample_weights(windows, y, "class")
    assert np.isclose(by_class.mean(), 1.0) and np.isclose(by_class[y == 0].sum(), by_class[y == 3].sum())
    both = sample_weights(windows, y, "class_participant")
    people = np.asarray([w.participant_id for w in windows])
    assert np.isclose(both.mean(), 1.0) and both[people == "p02"].mean() > both[people == "p01"].mean()


def test_cached_probabilities_match_the_model():
    class Model:
        classes_ = np.arange(2)

        def predict_proba(self, X):
            p = 1 / (1 + np.exp(-np.asarray(X)[:, 0]))
            return np.column_stack([1 - p, p])

    windows = [_window("p01", "NEUTRAL", v) for v in (-1, 0, 2)]
    cached = CachedProba(Model(), windows)
    X = np.asarray([w.features for w in windows])
    assert np.allclose(cached.predict_proba(X[::-1]), Model().predict_proba(X[::-1]))
