"""Demonstração de MQTT sobre IPv6, com TLS e senha, entre processos no notebook.

Uso (Linux, WSL ou macOS, com o Mosquitto instalado e o ambiente virtual ativo):

    python ops/iot/ipv6_demo.py --out docs/evidencias/<pasta>/ipv6-demo.json

O script:
1. cria uma pasta temporária privada com uma CA, o certificado do broker (SAN com o
   endereço IPv6 usado) e duas contas aleatórias (publicador e assinante);
2. inicia um Mosquitto só nesse endereço (padrão `::1`), só com TLS, sem anônimos e com ACL;
3. conecta um assinante e um publicador por IPv6, com verificação do certificado, e
   publica amostras de demonstração (`data_origin=demo`) no tópico do contrato v1;
4. para o broker, apaga a pasta temporária e grava um JSON de evidência SEM segredos:
   família de endereço dos sockets, endereços vistos pelo broker, versão TLS, mensagens
   enviadas e recebidas e as linhas de conexão do log do broker.

A evidência só vale como IPv6 se o campo `ipv6` sair `true`. Com `--address 127.0.0.1`
o script roda em IPv4 apenas para testar a própria lógica (`ipv6: false`).
Não acessa a placa, não abre porta para a rede e não altera o broker da bancada.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import ipaddress
import json
import os
from pathlib import Path
import secrets
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
import paho.mqtt.client as mqtt

DEVICE_ID = "ipv6_demo"
TOPIC = f"motionlab/v1/devices/{DEVICE_ID}/samples"
PUB_USER, SUB_USER = "ipv6_demo_pub", "ipv6_demo_sub"


def free_port(address: str) -> int:
    family = socket.AF_INET6 if ipaddress.ip_address(address).version == 6 else socket.AF_INET
    with socket.socket(family, socket.SOCK_STREAM) as s:
        s.bind((address, 0))
        return s.getsockname()[1]


def build_certificates(folder: Path, address: ipaddress.IPv4Address | ipaddress.IPv6Address) -> None:
    now = datetime.now(timezone.utc)
    ca_key = ec.generate_private_key(ec.SECP256R1())
    srv_key = ec.generate_private_key(ec.SECP256R1())
    ca_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "MotionLab IPv6 Demo CA")])
    ca = (x509.CertificateBuilder().subject_name(ca_name).issuer_name(ca_name)
          .public_key(ca_key.public_key()).serial_number(x509.random_serial_number())
          .not_valid_before(now - timedelta(minutes=5)).not_valid_after(now + timedelta(days=1))
          .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
          .add_extension(x509.KeyUsage(digital_signature=True, content_commitment=False, key_encipherment=False,
                                       data_encipherment=False, key_agreement=False, key_cert_sign=True,
                                       crl_sign=True, encipher_only=False, decipher_only=False), critical=True)
          .add_extension(x509.SubjectKeyIdentifier.from_public_key(ca_key.public_key()), critical=False)
          .sign(ca_key, hashes.SHA256()))
    srv = (x509.CertificateBuilder()
           .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, str(address))]))
           .issuer_name(ca_name).public_key(srv_key.public_key()).serial_number(x509.random_serial_number())
           .not_valid_before(now - timedelta(minutes=5)).not_valid_after(now + timedelta(days=1))
           .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
           .add_extension(x509.SubjectAlternativeName([x509.IPAddress(address)]), critical=False)
           .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
           .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), critical=False)
           .sign(ca_key, hashes.SHA256()))
    (folder / "ca.crt").write_bytes(ca.public_bytes(serialization.Encoding.PEM))
    (folder / "server.crt").write_bytes(srv.public_bytes(serialization.Encoding.PEM))
    key = srv_key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL,
                                serialization.NoEncryption())
    (folder / "server.key").write_bytes(key)
    (folder / "server.key").chmod(0o600)


def create_password_file(mosquitto_passwd: str, folder: Path, accounts: dict[str, str]) -> None:
    path = folder / "passwords"
    for index, (user, secret) in enumerate(accounts.items()):
        args = [mosquitto_passwd] + (["-c"] if index == 0 else []) + [str(path), user]
        # Senha pela entrada padrão, nunca na linha de comando nem no log.
        result = subprocess.run(args, input=f"{secret}\n{secret}\n", text=True,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30)
        if result.returncode:
            raise RuntimeError("mosquitto_passwd falhou; nenhum segredo foi exibido.")
    path.chmod(0o600)


def write_config(folder: Path, address: str, port: int, ipv6: bool) -> Path:
    (folder / "acl").write_text(
        f"user {PUB_USER}\ntopic write {TOPIC}\n\nuser {SUB_USER}\ntopic read {TOPIC}\n", encoding="utf-8")
    lines = [
        f"listener {port} {address}",
        f"socket_domain {'ipv6' if ipv6 else 'ipv4'}",
        "protocol mqtt",
        "allow_anonymous false",
        f"password_file {folder / 'passwords'}",
        f"acl_file {folder / 'acl'}",
        f"cafile {folder / 'ca.crt'}",
        f"certfile {folder / 'server.crt'}",
        f"keyfile {folder / 'server.key'}",
        "tls_version tlsv1.2",
        "require_certificate false",
        "persistence false",
        f"log_dest file {folder / 'broker.log'}",
        "log_type error",
        "log_type warning",
        "log_type notice",
        "log_type information",
        "connection_messages true",
        "log_timestamp_format %Y-%m-%dT%H:%M:%S",
    ]
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        # Rodando como root, o Mosquitto trocaria para o usuario `mosquitto`, que nao le a pasta privada.
        lines.append("user root")
    conf = folder / "mosquitto.conf"
    conf.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return conf


def wait_port(address: str, port: int, timeout: float = 10.0) -> None:
    family = socket.AF_INET6 if ipaddress.ip_address(address).version == 6 else socket.AF_INET
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        with socket.socket(family, socket.SOCK_STREAM) as s:
            s.settimeout(0.5)
            if s.connect_ex((address, port)) == 0:
                return
        time.sleep(0.1)
    raise TimeoutError("O broker não abriu a porta a tempo.")


def make_client(client_id: str, user: str, secret: str, ca: Path) -> mqtt.Client:
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=client_id, protocol=mqtt.MQTTv311)
    client.username_pw_set(user, secret)
    # Verificação completa: CA própria e endereço no SAN do certificado.
    client.tls_set(ca_certs=str(ca), cert_reqs=ssl.CERT_REQUIRED, tls_version=ssl.PROTOCOL_TLS_CLIENT)
    client.tls_insecure_set(False)
    return client


def socket_info(client: mqtt.Client) -> dict:
    sock = client.socket()
    info = {"family": "AF_INET6" if sock.family == socket.AF_INET6 else "AF_INET",
            "local_address": sock.getsockname()[0], "remote_address": sock.getpeername()[0]}
    if isinstance(sock, ssl.SSLSocket):
        info["tls_version"] = sock.version()
    return info


def run_demo(address: str, count: int, mosquitto: str, mosquitto_passwd: str) -> dict:
    ip = ipaddress.ip_address(address)
    ipv6 = ip.version == 6
    folder = Path(tempfile.mkdtemp(prefix="motionlab-ipv6-"))
    folder.chmod(0o700)
    broker = None
    try:
        build_certificates(folder, ip)
        accounts = {PUB_USER: secrets.token_urlsafe(24), SUB_USER: secrets.token_urlsafe(24)}
        create_password_file(mosquitto_passwd, folder, accounts)
        port = free_port(address)
        conf = write_config(folder, address, port, ipv6)
        broker = subprocess.Popen([mosquitto, "-c", str(conf)], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        try:
            wait_port(address, port)
        except TimeoutError:
            broker.terminate()
            detail = broker.communicate(timeout=5)[1].decode(errors="replace").strip().splitlines()[-3:]
            raise RuntimeError("O broker nao abriu a porta: " + " | ".join(detail)) from None

        received: list[dict] = []
        subscribed, done = threading.Event(), threading.Event()
        sub = make_client("motionlab_ipv6_sub", SUB_USER, accounts[SUB_USER], folder / "ca.crt")
        sub.on_subscribe = lambda c, u, mid, rc, props: subscribed.set()

        def on_message(c, u, msg):
            received.append(json.loads(msg.payload))
            if len(received) >= count:
                done.set()

        sub.on_message = on_message
        sub.connect(address, port)
        sub.subscribe(TOPIC, qos=1)
        sub.loop_start()
        if not subscribed.wait(10):
            raise TimeoutError("O assinante não confirmou a assinatura.")

        pub = make_client("motionlab_ipv6_pub", PUB_USER, accounts[PUB_USER], folder / "ca.crt")
        pub.connect(address, port)
        pub.loop_start()
        session = f"ipv6demo_{secrets.token_hex(4)}"
        acked = 0
        for idx in range(count):
            payload = {"schema_version": 1, "kind": "sample", "device_id": DEVICE_ID, "session_id": session,
                       "sample_idx": idx, "ts_ms": idx * 70, "data_origin": "demo", "distance_cm": 40.0,
                       "valid_ultrasonic": True, "ir_detected": False, "valid_ir": True,
                       "captured_at_iso": None, "clock_source": "monotonic_boot",
                       "physical_validation": "pending", "dropped_total": 0}
            info = pub.publish(TOPIC, json.dumps(payload), qos=1)
            info.wait_for_publish(5)
            acked += int(info.is_published())
        done.wait(10)
        sockets = {"publisher": socket_info(pub), "subscriber": socket_info(sub)}
        pub.loop_stop(); pub.disconnect()
        sub.loop_stop(); sub.disconnect()
    finally:
        if broker is not None:
            broker.terminate()
            try:
                broker.wait(5)
            except subprocess.TimeoutExpired:
                broker.kill()
        log_lines = []
        log_path = folder / "broker.log"
        if log_path.exists():
            log_lines = [ln for ln in log_path.read_text(encoding="utf-8", errors="replace").splitlines()
                         if "New client connected" in ln or "Opening ipv" in ln or "mosquitto version" in ln]
        shutil.rmtree(folder, ignore_errors=True)

    version = subprocess.run([mosquitto, "-h"], capture_output=True, text=True).stdout.splitlines()[:1]
    families = {s["family"] for s in sockets.values()}
    return {
        "kind": "mqtt_ipv6_demo",
        "generated_at_iso": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "ipv6": ipv6 and families == {"AF_INET6"},
        "listener_address": address,
        "broker": version[0] if version else "mosquitto",
        "tls": True, "auth": "password + ACL", "anonymous": False,
        "topic": TOPIC,
        "messages_published": count, "messages_acked_qos1": acked, "messages_received": len(received),
        "sockets": sockets,
        "broker_log_connections": log_lines,
        "data_origin": "demo",
        "scope": "Processos no notebook; a placa ESP32 nao participa desta demonstracao.",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--address", default="::1", help="Endereço de escuta do broker (padrão ::1).")
    parser.add_argument("--count", type=int, default=20, help="Amostras de demonstração publicadas.")
    parser.add_argument("--out", required=True, help="Arquivo JSON de evidência (sem segredos).")
    parser.add_argument("--mosquitto", default=shutil.which("mosquitto") or "mosquitto")
    parser.add_argument("--mosquitto-passwd", default=shutil.which("mosquitto_passwd") or "mosquitto_passwd")
    args = parser.parse_args(argv)
    try:
        ip = ipaddress.ip_address(args.address)
    except ValueError:
        parser.exit(2, "Endereço inválido.\n")
    if not (ip.is_loopback or ip.is_private or ip.is_link_local):
        parser.exit(2, "Use loopback ou um endereço da rede local; nada de endereço público.\n")
    if ip.is_link_local and ip.version == 6:
        parser.exit(2, "Endereço link-local (fe80::) exige zona; use ::1 ou um ULA/global da rede local.\n")
    try:
        result = run_demo(args.address, args.count, args.mosquitto, args.mosquitto_passwd)
    except (OSError, RuntimeError, TimeoutError, subprocess.SubprocessError) as exc:
        parser.exit(1, f"Demonstração interrompida: {exc}\n")
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    status = "IPv6 confirmado" if result["ipv6"] else "NAO e IPv6 (somente teste da logica)"
    print(f"{status}: {result['messages_received']}/{result['messages_published']} mensagens recebidas, "
          f"TLS {result['sockets']['publisher'].get('tls_version', '?')}. Evidência em {out}")
    return 0 if result["messages_received"] == result["messages_published"] else 1


if __name__ == "__main__":
    sys.exit(main())
