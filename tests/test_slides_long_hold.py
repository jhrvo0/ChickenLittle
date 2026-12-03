"""Air Slides: aproximar ou afastar passa o slide; segurar a mão parada na zona (5 s) volta 1."""
from terminal.motionlab.actions import RecordingKeySender
from terminal.motionlab.engine import MotionEngine
from terminal.motionlab.profiles import DEFAULT_PROFILES, ProfileStore
from terminal.motionlab.signals import PresenceHoldTracker
from terminal.communication.protocol import GestureEventPayload, GestureSource, GestureType, SensorFramePayload


class Clock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


def make(tmp_path):
    clock = Clock()
    engine = MotionEngine(store=ProfileStore(tmp_path / "s.json"), key_sender=RecordingKeySender(),
                          recognizers={}, data_root=tmp_path / "raw", clock=clock)
    engine.reset("ESP32_HW")
    engine.set_module("slides")
    engine.set_armed(True)
    engine.update_settings({"driver": "device"})
    return engine, clock


def frames(engine, clock, d, n, ts):
    for _ in range(n):
        ts += 70
        clock.t += 0.07
        engine.on_frame(SensorFramePayload(d, False, 0.0, d is not None), ts)
    return ts


def gesture(engine, name, ts):
    engine.on_device_gesture(GestureEventPayload(GestureType(name), 0.95, GestureSource.TINYML), ts)


def dispatched(engine):
    return [(e["gesture"], e["action"]) for e in engine.events if e["status"] == "dispatched"]


def test_deck_profiles_map_both_directions_to_next_and_long_hold_to_prev():
    deck = {p["id"]: p["bindings"] for p in DEFAULT_PROFILES}
    assert deck["deck"]["APPROACH"] == deck["deck"]["RETREAT"] == "slides.next"
    assert deck["deck"]["LONG_HOLD"] == "slides.prev"
    assert deck["deck-external"]["RETREAT"] == "present.next" and deck["deck-external"]["LONG_HOLD"] == "present.prev"


def test_presence_hold_fires_once_per_stay_and_rearms_when_hand_leaves():
    t = PresenceHoldTracker(hold_ms=10000)
    assert t.push(True, 0) == [] and t.push(True, 9990) == []
    assert t.push(True, 10000) == ["LONG_HOLD"] and t.push(True, 20000) == []
    assert t.push(False, 21300) == [] and t.push(True, 21400) == []   # ausência > 1,2 s rearma
    assert t.push(True, 31400) == ["LONG_HOLD"]


def test_presence_hold_survives_short_false_echoes():
    t = PresenceHoldTracker(hold_ms=10000)
    assert t.push(True, 0) == []
    for ts in range(70, 10000, 70):
        # um terço das leituras é eco falso (fora da zona ou sem eco), como no sensor da bancada
        t.push(ts % 210 != 0, ts)
    assert t.push(True, 10010) == ["LONG_HOLD"]


def test_approach_or_retreat_advance_and_hold_goes_back(tmp_path):
    engine, clock = make(tmp_path)
    ts = frames(engine, clock, 20.0, 5, 0)
    gesture(engine, "APPROACH", ts)                  # entrou com a mão: avança
    ts = frames(engine, clock, None, 30, ts)        # mão fora por ~2 s
    ts = frames(engine, clock, 20.0, 3, ts)
    gesture(engine, "RETREAT", ts)                   # afastar também avança
    assert dispatched(engine) == [("APPROACH", "slides.next"), ("RETREAT", "slides.next")]


def test_holding_five_seconds_goes_back_exactly_one_slide_and_exit_does_not_advance(tmp_path):
    engine, clock = make(tmp_path)
    assert engine.presence.hold_ms == 5000
    ts = frames(engine, clock, 20.0, 3, 0)
    gesture(engine, "APPROACH", ts)                  # entrou com a mão: avança
    ts = frames(engine, clock, 20.0, 4500 // 70, ts)
    assert [d for d in dispatched(engine) if d[0] == "LONG_HOLD"] == []   # 4,5 s ainda não volta
    ts = frames(engine, clock, 20.0, 700 // 70, ts)
    holds = [e for e in engine.events if e["gesture"] == "LONG_HOLD" and e["status"] == "dispatched"]
    assert len(holds) == 1 and holds[0]["action"] == "slides.prev" and "steps" not in holds[0]  # volta só 1
    gesture(engine, "RETREAT", ts)                   # tirar a mão não avança de novo
    assert engine.events[-1]["reason"] == "after_long_hold"
    ts = frames(engine, clock, None, 30, ts)        # mão fora: libera os gestos
    ts = frames(engine, clock, 20.0, 3, ts)
    gesture(engine, "APPROACH", ts)
    ts = frames(engine, clock, None, 30, ts)        # passou a mão e saiu: aí avança
    assert dispatched(engine)[-1] == ("APPROACH", "slides.next")


def test_long_hold_is_adjustable_and_bounded(tmp_path):
    engine, _ = make(tmp_path)
    engine.update_settings({"long_hold_ms": 5000})
    assert engine.presence.hold_ms == 5000
    for bad in (1000, 60000):
        try:
            engine.update_settings({"long_hold_ms": bad})
        except ValueError:
            continue
        raise AssertionError(bad)


def test_engine_hold_counts_through_noisy_ultrasonic(tmp_path):
    engine, clock = make(tmp_path)
    ts = 0
    readings = [20.0, 20.0, 201.3, 20.0, None, 64.0, 20.0, 20.0]  # ecos falsos do HC-SR04
    for i in range(5600 // 70):
        ts += 70
        clock.t += 0.07
        d = readings[i % len(readings)]
        engine.on_frame(SensorFramePayload(d, False, 0.0, d is not None), ts)
    assert [x for x in dispatched(engine) if x[0] == "LONG_HOLD"] == [("LONG_HOLD", "slides.prev")]


def test_entering_and_holding_goes_back_one_slide_without_advancing_first(tmp_path):
    """Mão que entra e fica: a aproximação da entrada não avança; o segurar volta 1 (saldo -1)."""
    engine, clock = make(tmp_path)
    ts = frames(engine, clock, 20.0, 3, 0)
    gesture(engine, "APPROACH", ts)                  # entrada: avanço fica esperando
    assert engine.events[-1]["status"] == "deferred" and dispatched(engine) == []
    ts = frames(engine, clock, 20.0, 5200 // 70, ts)
    gesture(engine, "RETREAT", ts)                   # tirar a mão depois do segurar
    ts = frames(engine, clock, None, 30, ts)
    assert dispatched(engine) == [("LONG_HOLD", "slides.prev")]


def test_quick_pass_in_and_out_advances_exactly_once(tmp_path):
    engine, clock = make(tmp_path)
    ts = frames(engine, clock, 20.0, 3, 0)
    gesture(engine, "APPROACH", ts)
    ts = frames(engine, clock, 20.0, 5, ts)
    gesture(engine, "RETREAT", ts)                   # saiu logo: vale um avanço só
    ts = frames(engine, clock, None, 30, ts)
    assert dispatched(engine) == [("APPROACH", "slides.next")]


def test_pass_without_exit_gesture_advances_when_hand_leaves_the_zone(tmp_path):
    engine, clock = make(tmp_path)
    ts = frames(engine, clock, 20.0, 3, 0)
    gesture(engine, "APPROACH", ts)
    ts = frames(engine, clock, 20.0, 1500 // 70, ts)   # ficou 1,5 s, menos que o segurar
    assert dispatched(engine) == []
    ts = frames(engine, clock, None, 30, ts)          # saiu pela lateral, sem afastar
    assert dispatched(engine) == [("APPROACH", "slides.next")]


def test_after_hold_a_gesture_counts_if_the_hand_stays_in_front(tmp_path):
    """Depois de voltar, não precisa tirar a mão: aproximar e ficar na frente do sensor passa."""
    engine, clock = make(tmp_path)
    ts = frames(engine, clock, 20.0, 5300 // 70, 0)
    assert dispatched(engine) == [("LONG_HOLD", "slides.prev")]
    gesture(engine, "APPROACH", ts)
    assert engine.events[-1]["status"] == "deferred"
    ts = frames(engine, clock, 15.0, 1100 // 70, ts)         # mão continua na zona
    assert dispatched(engine) == [("LONG_HOLD", "slides.prev"), ("APPROACH", "slides.next")]


def test_after_hold_pulling_the_hand_away_is_ignored(tmp_path):
    engine, clock = make(tmp_path)
    ts = frames(engine, clock, 20.0, 5300 // 70, 0)
    gesture(engine, "RETREAT", ts)                           # começou a tirar a mão
    ts = frames(engine, clock, 35.0, 3, ts)
    ts = frames(engine, clock, 120.0, 10, ts)                # saiu da zona
    assert dispatched(engine) == [("LONG_HOLD", "slides.prev")]
    assert any(e["reason"] == "exit_after_long_hold" for e in engine.events)


def test_after_hold_a_single_false_echo_does_not_cancel_the_gesture(tmp_path):
    engine, clock = make(tmp_path)
    ts = frames(engine, clock, 20.0, 5300 // 70, 0)
    gesture(engine, "APPROACH", ts)
    ts = frames(engine, clock, 15.0, 4, ts)
    ts = frames(engine, clock, 201.0, 1, ts)                 # eco falso isolado
    ts = frames(engine, clock, 15.0, 1000 // 70, ts)
    assert dispatched(engine)[-1] == ("APPROACH", "slides.next")
