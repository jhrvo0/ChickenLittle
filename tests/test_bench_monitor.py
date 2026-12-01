"""Monitor periódico de DIAG/IOT_DIAG (`python -m terminal.bench monitor`)."""
from __future__ import annotations

import io
import json

import pytest

from terminal.bench.__main__ import main
from terminal.bench.monitor import format_summary, parse_status_fields, query_status, run_monitor


def _ack(status: str, seq: int = 1) -> str:
    return json.dumps({"v": 1, "seq": seq, "type": "ack", "ts_ms": 0, "data": {"ack_seq": 0, "status": status}})


class FakeEndpoint:
    """Responde a cada comando com o próximo status da lista (ou nada, se `None`)."""

    def __init__(self, statuses):
        self.statuses = list(statuses)
        self.pending: list[str] = []
        self.written: list[str] = []
        self.seq = 0

    def write_line(self, line: str) -> None:
        self.written.append(line)
        if not self.pending and self.statuses:
            status = self.statuses.pop(0)
            if status is not None:
                self.seq += 1
                self.pending = ['{"lixo": ', _ack("ok", self.seq), _ack(status, self.seq + 1)]

    def read_all_lines(self) -> list[str]:
        out, self.pending = self.pending, []
        return out


class FakeClock:
    def __init__(self):
        self.t = 0.0

    def __call__(self) -> float:
        return self.t

    def sleep(self, dt: float) -> None:
        self.t += dt


def test_parse_status_fields_converts_integers_and_keeps_text():
    fields = parse_status_fields("diag:fw=0.5.0,inf_us=812,max_inf_us=950,heap=201000,mdl=mlp_compact")
    assert fields == {"fw": "0.5.0", "inf_us": 812, "max_inf_us": 950, "heap": 201000, "mdl": "mlp_compact"}
    assert parse_status_fields("iot:state=online,acked=40,dropped=2") == {"state": "online", "acked": 40, "dropped": 2}


def test_query_status_ignores_other_acks_and_bad_lines():
    ep = FakeEndpoint(["iot:state=online,acked=3"])
    assert query_status(ep, "IOT_DIAG", timeout_sec=0.5) == "iot:state=online,acked=3"
    assert ep.written[0] == "IOT_DIAG"


def test_query_status_returns_none_on_timeout():
    assert query_status(FakeEndpoint([None, None, None]), "DIAG", timeout_sec=0.2) is None


def test_run_monitor_records_each_answer_and_summarises_min_max_delta():
    statuses = [
        "diag:inf_us=800,max_inf_us=800,min_heap=210000,hwm_g=1500,drop_si=0,mdl=mlp",
        None,
        "diag:inf_us=900,max_inf_us=950,min_heap=205000,hwm_g=1400,drop_si=2,mdl=mlp",
    ]
    ep = FakeEndpoint(statuses)
    clock = FakeClock()
    out = io.StringIO()
    summary = run_monitor(ep, "DIAG", duration_sec=25, interval_sec=10, out=out, origin="PHYSICAL_ESP32",
                          timeout_sec=0.05, clock=clock, sleep=clock.sleep)

    assert (summary.requests, summary.answered, summary.timeouts) == (3, 2, 1)
    records = [json.loads(line) for line in out.getvalue().splitlines()]
    assert [r["kind"] for r in records] == ["sample", "timeout", "sample", "summary"]
    final = records[-1]
    assert final["is_physical_hardware"] is True
    assert final["numeric"]["max_inf_us"] == {"first": 800, "last": 950, "min": 800, "max": 950, "delta": 150}
    assert final["numeric"]["min_heap"]["min"] == 205000
    assert final["numeric"]["drop_si"]["delta"] == 2
    assert final["text_last"] == {"mdl": "mlp"}
    text = format_summary(summary)
    assert "max_inf_us" in text and "ATENCAO" not in text


def test_simulated_origin_is_flagged_as_not_a_measurement():
    clock = FakeClock()
    summary = run_monitor(FakeEndpoint(["diag:inf_us=1"]), "DIAG", 1, 5, io.StringIO(), "SIMULATION",
                          timeout_sec=0.05, clock=clock, sleep=clock.sleep)
    assert "NAO sao medicao da placa" in format_summary(summary)


def test_run_monitor_rejects_unknown_command_and_bad_timing():
    with pytest.raises(ValueError):
        run_monitor(FakeEndpoint([]), "PERIOD", 10, 1, io.StringIO(), "SIMULATION")
    with pytest.raises(ValueError):
        run_monitor(FakeEndpoint([]), "DIAG", 0, 1, io.StringIO(), "SIMULATION")


def test_cli_monitor_against_simulator_writes_jsonl(tmp_path, capsys):
    out = tmp_path / "evid" / "monitor.jsonl"
    code = main(["monitor", "--simulate", "--duration", "2", "--interval", "1", "--out", str(out)])
    assert code == 0
    records = [json.loads(line) for line in out.read_text(encoding="utf-8").splitlines()]
    assert records[-1]["kind"] == "summary" and records[-1]["origin"] == "SIMULATION"
    assert records[-1]["answered"] >= 1
    assert "ORIGEM: SIMULATION" in capsys.readouterr().out
