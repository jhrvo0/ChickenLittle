"""Demonstração MQTT/IPv6 (`ops/iot/ipv6_demo.py`).

Sem IPv6 no ambiente de teste, o fluxo completo roda em IPv4 e precisa sair
marcado `ipv6: false`; a evidência IPv6 de verdade é gerada no notebook.
"""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import shutil

import pytest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("ipv6_demo", ROOT / "ops/iot/ipv6_demo.py")
demo = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(demo)

HAS_MOSQUITTO = bool(shutil.which("mosquitto") and shutil.which("mosquitto_passwd"))


@pytest.mark.parametrize("address", ["8.8.8.8", "2001:4860:4860::8888", "fe80::1", "nao-e-ip"])
def test_rejects_public_link_local_and_invalid_addresses(address, tmp_path):
    with pytest.raises(SystemExit) as exc:
        demo.main(["--address", address, "--out", str(tmp_path / "x.json")])
    assert exc.value.code == 2
    assert not (tmp_path / "x.json").exists()


def test_broker_config_is_tls_only_with_auth_and_acl(tmp_path):
    conf = demo.write_config(tmp_path, "::1", 18883, ipv6=True).read_text(encoding="utf-8")
    assert "listener 18883 ::1" in conf and "socket_domain ipv6" in conf
    assert "allow_anonymous false" in conf and "certfile" in conf and "password_file" in conf
    acl = (tmp_path / "acl").read_text(encoding="utf-8")
    assert f"topic write {demo.TOPIC}" in acl and f"topic read {demo.TOPIC}" in acl


@pytest.mark.skipif(not HAS_MOSQUITTO, reason="Mosquitto não instalado")
def test_full_flow_over_ipv4_is_not_reported_as_ipv6_and_leaks_no_secret(tmp_path, monkeypatch):
    monkeypatch.setattr(demo.secrets, "token_urlsafe", lambda n=24: "SEGREDO-DE-TESTE-123")
    out = tmp_path / "evid.json"
    assert demo.main(["--address", "127.0.0.1", "--count", "3", "--out", str(out)]) == 0
    text = out.read_text(encoding="utf-8")
    result = json.loads(text)
    assert result["ipv6"] is False
    assert result["messages_received"] == result["messages_acked_qos1"] == 3
    assert result["sockets"]["publisher"]["family"] == "AF_INET"
    assert any("New client connected from 127.0.0.1" in ln for ln in result["broker_log_connections"])
    assert "SEGREDO-DE-TESTE-123" not in text
