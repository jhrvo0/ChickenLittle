"""Dispositivo simulado: leituras no contrato IoT v1, aceitas pelo armazenamento de telemetria."""
from __future__ import annotations

from itertools import islice

from ml.iot_ingestion import DEVICE_TOPIC, IotStore, validate_sample
from simulator.mqtt_device import iter_samples

TOPIC = DEVICE_TOPIC + "sim_esp32_01/samples"


def test_simulated_device_follows_the_iot_contract():
    # 400 leituras atravessam mais de uma sessão gerada: índice e relógio não podem reiniciar.
    samples = list(islice(iter_samples("sim_esp32_01", "boot_abc", seed=7), 400))
    for sample in samples:
        validate_sample(TOPIC, sample)
    assert [s["sample_idx"] for s in samples] == list(range(400))
    clock = [s["ts_ms"] for s in samples]
    steps = [later - earlier for earlier, later in zip(clock, clock[1:])]
    assert min(steps) >= 60 and max(steps) <= 80          # período do firmware: 70 ms ± 4
    assert any(not s["valid_ultrasonic"] and s["distance_cm"] == -1.0 for s in samples)   # há falhas de eco
    assert {s["data_origin"] for s in samples} == {"synthetic_simulator"}
    assert all(s["captured_at_iso"] is None and s["clock_source"] == "monotonic_boot" for s in samples)


def test_simulated_device_stream_is_persisted_in_order(tmp_path):
    store = IotStore(tmp_path / "telemetry.sqlite3")
    for sample in islice(iter_samples("sim_esp32_01", "boot_abc", seed=7), 60):
        assert store.persist(TOPIC, sample)["status"] == "persisted"
    assert len(next(iter(store.latest_windows()))) == 60


def test_simulated_device_is_deterministic_for_a_seed():
    first = list(islice(iter_samples("d", "boot_1", seed=3), 50))
    second = list(islice(iter_samples("d", "boot_1", seed=3), 50))
    assert first == second


def test_simulated_device_does_not_load_the_training_stack():
    """O dispositivo roda com pouca memória no Compose: ele não pode carregar o scikit-learn."""
    import subprocess
    import sys
    from pathlib import Path

    code = ("import sys, simulator.mqtt_device, ml.mqtt_ingestion, ml.collection.synthetic;"
            "print(sorted(m for m in ('sklearn', 'scipy', 'pandas', 'matplotlib') if m in sys.modules))")
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120,
                            cwd=Path(__file__).resolve().parents[1])
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "[]"


def test_device_waits_for_the_broker_and_retries_unconfirmed_samples(monkeypatch):
    """Publicar antes da conexão, ou sem confirmação do broker, não pode derrubar o dispositivo."""
    import json
    import threading
    from types import SimpleNamespace

    import paho.mqtt.client as mqtt

    from simulator import mqtt_device

    sent = []

    class FakeInfo:
        def __init__(self, ok):
            self.ok = ok

        def wait_for_publish(self, timeout=None):
            if not self.ok:
                raise RuntimeError("Message publish failed: The client is not currently connected.")

        def is_published(self):
            return self.ok

    class FakeClient:
        def __init__(self, *_args, **kwargs):
            self.attempts = 0

        def reconnect_delay_set(self, **_kwargs): pass
        def max_inflight_messages_set(self, _n): pass
        def max_queued_messages_set(self, _n): pass
        def connect_async(self, *_args): pass
        def disconnect(self): pass
        def loop_stop(self): pass

        def loop_start(self):
            # A conexão só fica pronta um instante depois, como num broker de verdade.
            threading.Timer(0.05, lambda: self.on_connect(self, None, None, SimpleNamespace(is_failure=False), None)).start()

        def publish(self, topic, payload, qos, retain):
            self.attempts += 1
            ok = self.attempts != 2          # a segunda tentativa fica sem confirmação
            if ok:
                sent.append((topic, json.loads(payload), qos, retain))
            return FakeInfo(ok)

    monkeypatch.setattr(mqtt, "Client", FakeClient)
    monkeypatch.setattr(mqtt_device.time, "sleep", lambda _seconds: None)
    monkeypatch.delenv("MOTIONLAB_MQTT_USERNAME", raising=False)
    monkeypatch.delenv("MOTIONLAB_MQTT_PASSWORD", raising=False)
    assert mqtt_device.run("broker", max_samples=5, realtime=False) == 5
    assert [payload["sample_idx"] for _, payload, _, _ in sent] == [0, 1, 2, 3, 4]   # nenhuma leitura perdida ou repetida
    assert all(topic == TOPIC and qos == 1 and retain is False for topic, _, qos, retain in sent)
