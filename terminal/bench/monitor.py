"""Monitoramento periódico de `DIAG` e `IOT_DIAG` para os ensaios de bancada.

Envia o comando a cada `interval_sec` durante `duration_sec`, grava cada resposta
em JSON Lines e resume os campos numéricos (primeiro, último, mínimo, máximo e
variação). Serve para medir na placa a latência de inferência (`inf_us`,
`max_inf_us`), a memória (`heap`, `min_heap`), a folga das pilhas (`hwm_*`) e os
contadores de descarte, e para acompanhar o Wi-Fi/MQTT durante quedas.

O resultado só vale como medição física quando a origem é `PHYSICAL_ESP32`; com
`--simulate` ele exercita a ferramenta, não a placa.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, TextIO

from terminal.communication.protocol import AckPayload, MessageType, ProtocolCodec, ProtocolError
from terminal.communication.transport import SerialEndpoint

#: Prefixo do status do ACK de cada comando suportado.
COMMAND_PREFIXES: dict[str, str] = {"DIAG": "diag:", "IOT_DIAG": "iot:"}

#: Campos de `DIAG` que interessam à medição de desempenho na placa.
DIAG_KEY_FIELDS: tuple[str, ...] = (
    "acq_us", "max_acq_us", "inf_us", "max_inf_us", "heap", "min_heap",
    "hwm_s", "hwm_g", "hwm_p", "hwm_c", "hwm_l",
    "samp", "win", "to_us", "drop_si", "drop_tx", "drop_g",
)


def parse_status_fields(status: str) -> dict[str, int | str]:
    """Converte `prefixo:k=v,k=v` em dicionário; valores inteiros viram `int`."""
    body = status.strip()
    if ":" in body.split("=", 1)[0]:
        body = body.split(":", 1)[1]
    fields: dict[str, int | str] = {}
    for token in body.split(","):
        if "=" not in token:
            continue
        key, value = (part.strip() for part in token.split("=", 1))
        if not key:
            continue
        try:
            fields[key] = int(value)
        except ValueError:
            fields[key] = value
    return fields


def query_status(
    endpoint: SerialEndpoint,
    command: str,
    timeout_sec: float = 2.5,
    step_callback: Callable[[], None] | None = None,
) -> str | None:
    """Envia `command` e devolve o status do ACK com o prefixo esperado, ou `None` no prazo."""
    prefix = COMMAND_PREFIXES[command]
    codec = ProtocolCodec()
    endpoint.read_all_lines()
    endpoint.write_line(command)
    deadline = time.monotonic() + timeout_sec
    next_request = time.monotonic() + 0.5
    while time.monotonic() <= deadline:
        if time.monotonic() >= next_request:
            # Abrir a USB pode reiniciar a placa; o comando é idempotente.
            endpoint.write_line(command)
            next_request = time.monotonic() + 0.5
        if step_callback is not None:
            step_callback()
        lines = endpoint.read_all_lines()
        if not lines:
            time.sleep(0.01)
            continue
        for line in lines:
            try:
                env = codec.decode(line)
            except ProtocolError:
                continue
            if env.type == MessageType.ACK:
                status = AckPayload.from_dict(env.data).status
                if status.startswith(prefix):
                    return status
    return None


@dataclass
class MonitorSummary:
    """Resumo de uma sessão de monitoramento."""

    command: str
    origin: str
    started_at_iso: str
    duration_sec: float
    interval_sec: float
    requests: int = 0
    answered: int = 0
    timeouts: int = 0
    stats: dict[str, dict[str, int]] = field(default_factory=dict)
    last_text: dict[str, str] = field(default_factory=dict)

    def add(self, fields: dict[str, int | str]) -> None:
        for key, value in fields.items():
            if isinstance(value, int):
                cur = self.stats.get(key)
                if cur is None:
                    self.stats[key] = {"first": value, "last": value, "min": value, "max": value}
                else:
                    cur["last"] = value
                    cur["min"] = min(cur["min"], value)
                    cur["max"] = max(cur["max"], value)
            else:
                self.last_text[key] = value

    def to_dict(self) -> dict:
        out = {
            "kind": "summary",
            "command": self.command,
            "origin": self.origin,
            "is_physical_hardware": self.origin == "PHYSICAL_ESP32",
            "started_at_iso": self.started_at_iso,
            "duration_sec": self.duration_sec,
            "interval_sec": self.interval_sec,
            "requests": self.requests,
            "answered": self.answered,
            "timeouts": self.timeouts,
            "numeric": {k: {**v, "delta": v["last"] - v["first"]} for k, v in sorted(self.stats.items())},
            "text_last": dict(sorted(self.last_text.items())),
        }
        return out


def run_monitor(
    endpoint: SerialEndpoint,
    command: str,
    duration_sec: float,
    interval_sec: float,
    out: TextIO,
    origin: str,
    step_callback: Callable[[], None] | None = None,
    timeout_sec: float = 2.5,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> MonitorSummary:
    """Consulta `command` periodicamente, grava cada resposta em `out` e devolve o resumo."""
    if command not in COMMAND_PREFIXES:
        raise ValueError(f"Comando nao suportado: {command}")
    if duration_sec <= 0 or interval_sec <= 0:
        raise ValueError("duration_sec e interval_sec precisam ser positivos")

    summary = MonitorSummary(
        command=command,
        origin=origin,
        started_at_iso=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        duration_sec=float(duration_sec),
        interval_sec=float(interval_sec),
    )
    start = clock()
    next_at = start
    while True:
        now = clock()
        if now - start > duration_sec:
            break
        if now < next_at:
            sleep(min(next_at - now, 0.5))
            if step_callback is not None:
                step_callback()
            continue
        next_at += interval_sec
        summary.requests += 1
        status = query_status(endpoint, command, timeout_sec=timeout_sec, step_callback=step_callback)
        t_rel = round(clock() - start, 3)
        if status is None:
            summary.timeouts += 1
            record = {"kind": "timeout", "t_s": t_rel, "command": command}
        else:
            summary.answered += 1
            fields = parse_status_fields(status)
            summary.add(fields)
            record = {"kind": "sample", "t_s": t_rel, "command": command, "status": status, "fields": fields}
        out.write(json.dumps(record, ensure_ascii=False) + "\n")
        out.flush()

    out.write(json.dumps(summary.to_dict(), ensure_ascii=False) + "\n")
    out.flush()
    return summary


def format_summary(summary: MonitorSummary) -> str:
    """Texto curto para o terminal: campos-chave de `DIAG` ou todos os numéricos de `IOT_DIAG`."""
    data = summary.to_dict()
    lines = [
        f"=== MONITOR {summary.command} [ORIGEM: {summary.origin}] ===",
        f"Duracao: {summary.duration_sec:.0f} s | intervalo: {summary.interval_sec:.0f} s | "
        f"respostas: {summary.answered}/{summary.requests} | sem resposta: {summary.timeouts}",
    ]
    if summary.origin != "PHYSICAL_ESP32":
        lines.append("ATENCAO: origem simulada; estes numeros NAO sao medicao da placa.")
    keys = [k for k in DIAG_KEY_FIELDS if k in data["numeric"]] if summary.command == "DIAG" else list(data["numeric"])
    for key in keys:
        s = data["numeric"][key]
        lines.append(f"  {key:<12} min={s['min']:<10} max={s['max']:<10} primeiro={s['first']:<10} "
                     f"ultimo={s['last']:<10} variacao={s['delta']}")
    for key, value in data["text_last"].items():
        lines.append(f"  {key:<12} {value}")
    return "\n".join(lines)


def open_output(path: str | Path) -> TextIO:
    """Abre o arquivo JSON Lines de saída, criando a pasta se preciso."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    return p.open("a", encoding="utf-8")
