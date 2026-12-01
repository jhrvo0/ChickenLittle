"""Monitoramento em tempo de execução da stack: sondas de serviço para a API e o dashboard.

Um `StackMonitor` roda numa thread da API de inferência e, a cada poucos segundos, testa cada
serviço configurado (HTTP ou TCP). O resultado fica em memória: quem consulta recebe a última
leitura de imediato, sem esperar uma sonda lenta.
"""
from __future__ import annotations

from concurrent.futures import CancelledError, ThreadPoolExecutor, TimeoutError as DeadlineExceeded
import datetime as dt
import json
import socket
from threading import Event, Lock, Thread
import time
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import urlopen


def parse_target(text):
    """Aceita `nome=http://host:porta/caminho` ou `nome=tcp://host:porta`."""
    name, separator, url = str(text).partition("=")
    try:
        parsed = urlsplit(url)
        valid = bool(separator and name and parsed.scheme in ("http", "tcp") and parsed.hostname and parsed.port)
    except ValueError:
        valid = False
    if not valid:
        raise ValueError("Serviço monitorado: nome=http://host:porta/caminho ou nome=tcp://host:porta.")
    return name, url


def unhealthy_components(content_type, body):
    """Relatório de saúde por componente (formato do Airflow): devolve os que não estão `healthy`.

    O Airflow responde HTTP 200 mesmo com o agendador parado; o estado de cada componente vem no
    corpo. Qualquer outra resposta (texto, JSON de outro formato) não é analisada.
    """
    if "json" not in (content_type or ""):
        return ""
    try:
        report = json.loads(body)
    except ValueError:
        return ""
    if not isinstance(report, dict) or not report or not all(isinstance(part, dict) and "status" in part for part in report.values()):
        return ""
    return ", ".join(f"{name}: {part['status']}" for name, part in report.items() if part["status"] != "healthy")


def probe(url, timeout=2.0):
    """Uma sonda: resposta HTTP 2xx ou conexão TCP aceita. Devolve (ok, latência em ms, detalhe)."""
    parsed = urlsplit(url)
    started = time.monotonic()
    try:
        if parsed.scheme == "tcp":
            with socket.create_connection((parsed.hostname, parsed.port), timeout=timeout):
                detail = "conexão aceita"
        else:
            with urlopen(url, timeout=timeout) as response:
                detail = f"HTTP {response.status}"
                unhealthy = unhealthy_components(response.headers.get("Content-Type"), response.read(65536))
            if unhealthy:
                return False, None, unhealthy
    except HTTPError as exc:
        return False, None, f"HTTP {exc.code}"
    except (OSError, ValueError) as exc:
        return False, None, type(exc).__name__
    return True, round((time.monotonic() - started) * 1000, 1), detail


class StackMonitor:
    """Sonda os serviços em segundo plano e guarda o último estado de cada um."""

    def __init__(self, targets, interval=5.0, timeout=2.0, probe_fn=probe):
        self.targets = [parse_target(t) if isinstance(t, str) else tuple(t) for t in targets]
        self.interval, self.timeout, self._probe = interval, timeout, probe_fn
        self._lock, self._stop = Lock(), Event()
        self._state = {name: {"name": name, "target": url, "status": "pending", "latency_ms": None,
                              "detail": "aguardando a primeira sonda", "checked_at_iso": None, "since_iso": None}
                       for name, url in self.targets}
        self._pool = ThreadPoolExecutor(max_workers=max(1, len(self.targets)), thread_name_prefix="probe")
        self._thread = Thread(target=self._run, name="motionlab-monitor", daemon=True)

    def start(self):
        self._thread.start()
        return self

    def close(self):
        self._stop.set()
        self._pool.shutdown(wait=False, cancel_futures=True)

    def check_once(self):
        """Uma rodada de sondas, todas em paralelo e com prazo total."""
        pending = {name: self._pool.submit(self._probe, url, self.timeout) for name, url in self.targets}
        now = dt.datetime.now(dt.timezone.utc).isoformat()
        for name, future in pending.items():
            try:
                ok, latency, detail = future.result(timeout=self.timeout + 1.0)
            except DeadlineExceeded:
                # A resolução do nome de um serviço parado pode passar do timeout do socket.
                ok, latency, detail = False, None, "sem resposta no prazo"
            except Exception as exc:  # uma sonda defeituosa não derruba o monitor
                ok, latency, detail = False, None, type(exc).__name__
            status = "up" if ok else "down"
            with self._lock:
                previous = self._state[name]
                self._state[name] = {**previous, "status": status, "latency_ms": latency, "detail": detail,
                                     "checked_at_iso": now,
                                     "since_iso": previous["since_iso"] if previous["status"] == status else now}

    def _run(self):
        while not self._stop.is_set():
            try:
                self.check_once()
            except (RuntimeError, CancelledError):
                return  # pool encerrado durante o desligamento
            self._stop.wait(self.interval)

    def snapshot(self):
        with self._lock:
            return [dict(self._state[name]) for name, _ in self.targets]
