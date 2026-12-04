"""Sistema embarcado simulado: publica leituras por MQTT no mesmo contrato da ESP32 (IoT v1).

Cada leitura vai em uma mensagem para `motionlab/v1/devices/<device_id>/samples`, com QoS 1, no
período do firmware (70 ms). O dispositivo repete, sem parar, sessões do gerador sintético: trechos
de repouso alternados com os três gestos. As leituras saem sem rótulo, como as da placa, e com
`data_origin = synthetic_simulator`.

Uso: python -m simulator.mqtt_device --host mqtt
"""
from __future__ import annotations

import argparse
import json
import random
import secrets
import threading
import time

DEVICE_TOPIC = "motionlab/v1/devices/"


def iter_samples(device_id, session_id, seed=42):
    """Gera, sem fim, as leituras de um boot: índice e relógio só crescem, como no firmware."""
    from ml.collection.synthetic import generate_synthetic_session

    rng = random.Random(seed)
    sample_idx, clock_ms, round_number = 0, 0, 0
    while True:
        round_number += 1
        # Cada sessão gerada simula uma pessoa um pouco diferente, como no dataset bootstrap.
        rows = generate_synthetic_session("device", f"round_{round_number}", rng.randint(1, 1_000_000),
                                          participant_bias_cm=rng.uniform(-3.0, 3.0),
                                          speed_scale=rng.uniform(0.88, 1.12))
        previous = 0
        for row in rows:
            clock_ms += row.ts_ms - previous       # mantém o intervalo de cada leitura (70 ms ± 4)
            previous = row.ts_ms
            valid = bool(row.valid_ultrasonic and row.distance_cm is not None)
            yield {"schema_version": 1, "kind": "sample", "device_id": device_id, "session_id": session_id,
                   "sample_idx": sample_idx, "ts_ms": clock_ms, "data_origin": "synthetic_simulator",
                   "distance_cm": float(row.distance_cm) if valid else -1.0, "valid_ultrasonic": valid,
                   "ir_detected": bool(row.ir_detected), "valid_ir": True, "captured_at_iso": None,
                   "clock_source": "monotonic_boot", "physical_validation": "pending", "dropped_total": 0}
            sample_idx += 1


def run(host, port=1883, *, device_id="sim_esp32_01", seed=42, max_samples=None, realtime=True, ca_file=None):
    """Publica as leituras no ritmo em que foram geradas e devolve quantas o broker confirmou."""
    import paho.mqtt.client as mqtt

    from ml.mqtt_ingestion import configure_client

    session_id = "boot_" + secrets.token_hex(16)   # um identificador novo a cada inicialização
    topic = f"{DEVICE_TOPIC}{device_id}/samples"
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=device_id)
    configure_client(client, ca_file=ca_file)
    connected = threading.Event()

    def on_connect(_client, _userdata, _flags, reason_code, _properties):
        if not reason_code.is_failure:
            connected.set()

    client.on_connect = on_connect
    client.on_disconnect = lambda *_args: connected.clear()
    client.connect_async(host, port)
    client.loop_start()
    print(json.dumps({"status": "started", "device_id": device_id, "session_id": session_id, "topic": topic}), flush=True)
    published, started, first_ts = 0, time.monotonic(), None
    try:
        for sample in iter_samples(device_id, session_id, seed):
            if max_samples is not None and published >= max_samples:
                break
            if realtime:
                first_ts = sample["ts_ms"] if first_ts is None else first_ts
                delay = started + (sample["ts_ms"] - first_ts) / 1000 - time.monotonic()
                if delay > 0:
                    time.sleep(delay)
                elif delay < -2:
                    # Depois de uma queda do broker, retoma o ritmo de 70 ms em vez de despejar o atraso.
                    started = time.monotonic() - (sample["ts_ms"] - first_ts) / 1000
            # Uma publicação pendente por vez, como no firmware. Sem conexão ou sem confirmação do
            # broker, espera e tenta a mesma leitura de novo.
            while True:
                if not connected.wait(timeout=5):
                    continue
                info = client.publish(topic, json.dumps(sample, separators=(",", ":")), qos=1, retain=False)
                try:
                    info.wait_for_publish(timeout=10)
                    confirmed = info.is_published()
                except (RuntimeError, ValueError):
                    confirmed = False
                if confirmed:
                    break
                time.sleep(1)
            published += 1
            if published % 500 == 0:
                print(json.dumps({"status": "publishing", "samples": published, "ts_ms": sample["ts_ms"]}), flush=True)
    except KeyboardInterrupt:
        pass
    finally:
        client.disconnect()
        client.loop_stop()
    return published


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=1883)
    parser.add_argument("--device-id", default="sim_esp32_01", help="Identificador do dispositivo; também é o client ID MQTT.")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--max-samples", type=int, help="Encerra após publicar esta quantidade; padrão: sem fim.")
    parser.add_argument("--mqtt-ca", help="CA PEM para TLS; valida certificado e hostname do broker.")
    args = parser.parse_args(argv)
    total = run(args.host, args.port, device_id=args.device_id, seed=args.seed, max_samples=args.max_samples,
                ca_file=args.mqtt_ca)
    print(json.dumps({"status": "stopped", "samples": total}), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
