"""Conexão automática do dashboard à ESP32 (`python -m terminal.web --serial-port auto`)."""
from terminal.web.server import autoconnect, pick_serial_port

PORTS = [
    {"device": "/dev/cu.Bluetooth-Incoming-Port", "description": "n/a"},
    {"device": "/dev/cu.usbserial-0001", "description": "CP2102 USB to UART Bridge Controller"},
    {"device": "DEMO", "description": "Demonstração — sem ESP32"},
]


def test_auto_picks_the_usb_serial_port_and_never_demo():
    assert pick_serial_port(PORTS, "auto") == "/dev/cu.usbserial-0001"
    assert pick_serial_port(PORTS[:1] + PORTS[2:], "auto") is None


def test_explicit_port_must_exist():
    assert pick_serial_port(PORTS, "/dev/cu.usbserial-0001") == "/dev/cu.usbserial-0001"
    assert pick_serial_port(PORTS, "COM9") is None
    assert pick_serial_port(PORTS, "DEMO") is None


class _Session:
    def __init__(self, appear_after: int):
        self.calls, self.appear_after, self.connected = 0, appear_after, None

    def ports(self):
        self.calls += 1
        return PORTS if self.calls > self.appear_after else PORTS[:1]

    def connect(self, port):
        self.connected = port


def test_autoconnect_waits_for_the_board_to_appear():
    session = _Session(appear_after=2)
    assert autoconnect(session, "auto", attempts=5, wait_s=0) == "/dev/cu.usbserial-0001"
    assert session.connected == "/dev/cu.usbserial-0001"


def test_autoconnect_gives_up_without_a_board():
    session = _Session(appear_after=99)
    assert autoconnect(session, "auto", attempts=3, wait_s=0) is None
    assert session.connected is None
