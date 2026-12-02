"""Air Slides: aproximar ou afastar passa o slide; segurar a mão parada na zona (10 s) volta."""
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
    return [(e["gesture"], e["action"], e["steps"]) for e in engine.events if e["status"] == "dispatched"]


def test_deck_profiles_map_both_directions_to_next_and_long_hold_to_prev():
    deck = {p["id"]: p["bindings"] for p in DEFAULT_PROFILES}
    assert deck["deck"]["APPROACH"] == deck["deck"]["RETREAT"] == "slides.next"
    assert deck["deck"]["LONG_HOLD"] == "slides.prev"
    assert deck["deck-external"]["RETREAT"] == "present.next" and deck["deck-external"]["LONG_HOLD"] == "present.prev"


def test_presence_hold_fires_once_per_stay_and_rearms_when_hand_leaves():
    t = PresenceHoldTracker(hold_ms=10000)
    assert t.push(True, 0) == [] and t.push(True, 9990) == []
    assert t.push(True, 10000) == ["LONG_HOLD"] and t.push(True, 20000) == []
    assert t.push(False, 20100) == [] and t.push(True, 20200) == []
    assert t.push(True, 30200) == ["LONG_HOLD"]


def test_approach_or_retreat_advance_and_hold_goes_back(tmp_path):
    engine, clock = make(tmp_path)
    ts = frames(engine, clock, 20.0, 5, 0)
    gesture(engine, "APPROACH", ts)                  # entrou com a mão: avança
    ts = frames(engine, clock, None, 30, ts)        # mão fora por ~2 s
    ts = frames(engine, clock, 20.0, 3, ts)
    gesture(engine, "RETREAT", ts)                   # afastar também avança
    assert dispatched(engine) == [("APPROACH", "slides.next", 1), ("RETREAT", "slides.next", 1)]


def test_holding_ten_seconds_goes_to_previous_slide_and_exit_does_not_advance(tmp_path):
    engine, clock = make(tmp_path)
    ts = frames(engine, clock, 20.0, 3, 0)
    gesture(engine, "APPROACH", ts)                  # +1 ao entrar
    ts = frames(engine, clock, 20.0, 9000 // 70, ts)
    assert [d for d in dispatched(engine) if d[0] == "LONG_HOLD"] == []   # 9 s ainda não volta
    ts = frames(engine, clock, 20.0, 1500 // 70, ts)
    hold = [d for d in dispatched(engine) if d[0] == "LONG_HOLD"]
    assert hold == [("LONG_HOLD", "slides.prev", 2)]  # desfaz o +1 da entrada e volta um
    gesture(engine, "RETREAT", ts)                   # tirar a mão não avança de novo
    assert engine.events[-1]["reason"] == "after_long_hold"
    ts = frames(engine, clock, None, 30, ts)        # mão fora: libera os gestos
    ts = frames(engine, clock, 20.0, 3, ts)
    gesture(engine, "APPROACH", ts)
    assert dispatched(engine)[-1] == ("APPROACH", "slides.next", 1)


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
