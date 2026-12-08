import json
import os
import socket
import subprocess
import threading
import time

import pytest

from kami import paths
from kami.core import a2s


class FakeValveServer:
    """Локальный UDP-сервер, отвечающий как CS2: сначала challenge, потом S2A_INFO."""

    def __init__(self, name="Test CS2"):
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("127.0.0.1", 0))
        self.port = self.sock.getsockname()[1]
        self.name = name
        self.sock.settimeout(0.2)
        self.stop = False
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        while not self.stop:
            try:
                data, addr = self.sock.recvfrom(2048)
            except OSError:
                continue
            if data.startswith(a2s.QUERY):
                if data[len(a2s.QUERY):] == b"ABCD":
                    self.sock.sendto(b"\xff\xff\xff\xff\x49\x11" + self.name.encode() + b"\x00map\x00", addr)
                else:
                    self.sock.sendto(b"\xff\xff\xff\xff\x41ABCD", addr)

    def close(self):
        self.stop = True
        self.sock.close()


def test_parse_reply_challenge_and_info():
    assert a2s.parse_reply(b"\xff\xff\xff\xff\x41WXYZ") == ("challenge", b"WXYZ")
    assert a2s.parse_reply(b"\xff\xff\xff\xff\x49\x11Epidemics\x00de_dust2\x00") == ("info", "Epidemics")
    with pytest.raises(ValueError):
        a2s.parse_reply(b"junk")


def test_socks_udp_header_roundtrip():
    pkt = a2s.socks_udp_wrap("142.132.134.89", 27015, b"hello")
    assert pkt[:4] == b"\x00\x00\x00\x01" and pkt[8:10] == (27015).to_bytes(2, "big")
    assert a2s.socks_udp_unwrap(pkt) == b"hello"


def test_ping_direct_against_fake_server():
    srv = FakeValveServer()
    try:
        ms, name = a2s.ping("127.0.0.1", srv.port)
        assert ms is not None and ms < 200 and name == "Test CS2"
    finally:
        srv.close()


def test_ping_through_xray_socks_udp(tmp_path):
    """Настоящий xray (без TUN, только localhost): SOCKS5 UDP ASSOCIATE -> freedom -> фейковый сервер."""
    from kami.core.xray import free_port
    srv = FakeValveServer("Via Xray")
    port = free_port()
    cfg = {"log": {"loglevel": "none"},
           "inbounds": [{"listen": "127.0.0.1", "port": port, "protocol": "socks",
                         "settings": {"auth": "noauth", "udp": True, "ip": "127.0.0.1"}}],
           "outbounds": [{"protocol": "freedom"}]}
    p = tmp_path / "x.json"
    p.write_text(json.dumps(cfg), "utf-8")
    proc = subprocess.Popen([str(paths.XRAY_EXE), "run", "-c", str(p)], stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL)
    try:
        for _ in range(50):
            try:
                socket.create_connection(("127.0.0.1", port), 0.1).close()
                break
            except OSError:
                time.sleep(0.1)
        ms, name = a2s.ping("127.0.0.1", srv.port, socks_port=port)
        assert ms is not None and name == "Via Xray"
    finally:
        proc.kill()
        srv.close()


# ---------- игровой маршрутизатор ----------

def test_choose_prefers_direct_unless_vpn_clearly_faster():
    from kami.core.gameroute import choose
    assert choose({"direct": 120, "g2": 58, "fr": 70}) == "g2"
    assert choose({"direct": 62, "g2": 58}) == "direct"          # разница в пределах 5 мс — без лишнего хопа
    assert choose({"direct": None, "g2": 80}) == "g2"             # напрямую сервер недоступен
    assert choose({"direct": None, "g2": None}) is None


def test_parse_access_game_servers_only():
    from kami.core.gameroute import parse_access
    lines = ["2026/12/08 from udp:127.0.0.1:5000 accepted udp:142.132.134.89:27015 [game-in -> direct]",
             "2026/12/08 from udp:127.0.0.1:5001 accepted udp:8.8.8.8:53 [game-in -> direct]",
             "2026/12/08 from tcp:127.0.0.1:5002 accepted tcp:1.2.3.4:443 [game-in -> direct]",
             "2026/12/08 from udp:127.0.0.1:5000 accepted udp:142.132.134.89:27015 [game-in -> direct]",
             "2026/12/08 from udp:127.0.0.1:5003 accepted udp:155.133.248.10:27020 [game-in -> via-g2]"]
    assert parse_access(lines) == [("142.132.134.89", 27015), ("155.133.248.10", 27020)]


def test_game_routing_falls_back_to_direct_without_backend():
    from kami.core.gameroute import game_routing
    r = game_routing({"g2": 1001}, "fr", {"142.132.134.89": "g2", "1.2.3.4": "fr"})["rules"]
    assert {"ip": ["142.132.134.89"], "outboundTag": "via-g2"} in r
    assert {"ip": ["1.2.3.4"], "outboundTag": "direct"} in r            # у «fr» нет бэкенда
    assert r[-1] == {"inboundTag": ["game-in"], "outboundTag": "direct"}


def test_game_config_valid_for_xray(tmp_path):
    from kami.core.gameroute import build_game_config
    cfg = build_game_config(30001, 30002, str(tmp_path / "a.log"), {"g2": 30003}, "g2", {"142.132.134.89": "g2"})
    p = tmp_path / "g.json"
    p.write_text(json.dumps(cfg), "utf-8")
    out = subprocess.run([str(paths.XRAY_EXE), "run", "-test", "-c", str(p)], capture_output=True, text=True)
    assert "Configuration OK" in out.stdout, out.stdout + out.stderr


def test_router_logs_game_server_and_measure_direct(tmp_path):
    """Настоящий маршрутизатор на localhost: игра шлёт A2S через него, сервер появляется в журнале;
    measure() без серверов подписки меряет только «напрямую»."""
    from kami.core.gameroute import build_game_config, measure, parse_access
    from kami.core.xray import free_port
    srv = FakeValveServer("Router Test")
    port, api = free_port(), free_port()
    logf = tmp_path / "access.log"
    cfg = build_game_config(port, api, str(logf), {}, "direct", {})
    p = tmp_path / "r.json"
    p.write_text(json.dumps(cfg), "utf-8")
    proc = subprocess.Popen([str(paths.XRAY_EXE), "run", "-c", str(p)], stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL)
    try:
        for _ in range(50):
            try:
                socket.create_connection(("127.0.0.1", port), 0.1).close()
                break
            except OSError:
                time.sleep(0.1)
        ms, name = a2s.ping("127.0.0.1", srv.port, socks_port=port)
        assert ms is not None and name == "Router Test"
        time.sleep(0.5)
        text = logf.read_text("utf-8", "replace")
        assert f"accepted udp:127.0.0.1:{srv.port}" in text
        results, nm = measure("127.0.0.1", srv.port, [])
        assert results["direct"] is not None and nm == "Router Test"
    finally:
        proc.kill()
        srv.close()


def test_router_hot_adds_backend_and_rules(tmp_path):
    """api ado + api adrules на работающем маршрутизаторе — тот же формат файлов, что в GameRouter._push."""
    from kami.core.gameroute import _xray_api, build_game_config, game_routing
    from kami.core.xray import free_port
    port, api = free_port(), free_port()
    p = tmp_path / "r.json"
    p.write_text(json.dumps(build_game_config(port, api, str(tmp_path / "a.log"), {}, "direct", {})), "utf-8")
    proc = subprocess.Popen([str(paths.XRAY_EXE), "run", "-c", str(p)], stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL)
    try:
        time.sleep(1.5)
        server = f"--server=127.0.0.1:{api}"
        ob = tmp_path / "ob.json"
        ob.write_text(json.dumps({"outbounds": build_game_config(0, 0, "", {"g2": 40123}, "direct", {})["outbounds"][1:]}))
        assert _xray_api("ado", server, ob)
        rules = tmp_path / "rules.json"
        rules.write_text(json.dumps({"routing": game_routing({"g2": 40123}, "g2", {"142.132.134.89": "g2"})}))
        assert _xray_api("adrules", server, rules)
        ls = subprocess.run([str(paths.XRAY_EXE), "api", "lsrules", server], capture_output=True, text=True).stdout
        assert ls.count("via-g2") == 2                        # правило сервера + путь по умолчанию
    finally:
        proc.kill()


def test_engine_state_exposes_game_router(monkeypatch):
    from kami.core import engine as eng
    from kami.core.gameroute import GameRouter
    e = eng.Engine.__new__(eng.Engine)
    e.game = GameRouter(type("X", (), {"procs": {}})(), dict)
    e.game.current = "1.2.3.4:27015"
    src = open(eng.__file__, encoding="utf-8").read()
    assert "\"game\": self.game.state()" in src          # поле game отдаётся интерфейсу
    st = e.game.state()
    assert st["current"] == "1.2.3.4:27015" and st["running"] is False
