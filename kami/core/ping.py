"""Проверка задержки серверов: время HTTP-запроса generate_204 через сам сервер.

Все серверы проверяются одним временным xray: на каждый — свой SOCKS-вход и его основной outbound.
"""
import copy
import json
import os
import socket
import struct
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor

from .. import paths
from .xray import free_port

URL_HOST, URL_PATH = "www.gstatic.com", "/generate_204"
SERVICE = {"freedom", "blackhole", "loopback", "dns"}


def main_outbound(config: dict) -> dict | None:
    """Основной прокси-outbound конфига: тег «proxy», иначе первый не служебный."""
    obs = [o for o in config.get("outbounds", []) if o.get("protocol") not in SERVICE]
    for o in obs:
        if o.get("tag") == "proxy":
            return o
    return obs[0] if obs else None


def build_ping_config(servers: list, ports: list[int], udp: bool = False, direct_port: int | None = None) -> dict:
    """Временный xray для замеров: на каждый сервер свой SOCKS-вход; direct_port — вход «напрямую»."""
    inbounds, outbounds, rules = [], [{"tag": "direct", "protocol": "freedom"}], []
    if direct_port:
        inbounds.append({"tag": "in-direct", "listen": "127.0.0.1", "port": direct_port, "protocol": "socks",
                         "settings": {"auth": "noauth", "udp": udp, "ip": "127.0.0.1"}})
        rules.append({"inboundTag": ["in-direct"], "outboundTag": "direct"})
    for i, (srv, port) in enumerate(zip(servers, ports)):
        ob = main_outbound(srv.config)
        if ob is None:
            continue
        ob = copy.deepcopy(ob)
        ob["tag"] = f"p{i}"
        sock = (ob.get("streamSettings") or {}).get("sockopt") or {}
        sock.pop("dialerProxy", None)  # цепочки через другие outbound в тесте не поддерживаем
        inbounds.append({"tag": f"in{i}", "listen": "127.0.0.1", "port": port, "protocol": "socks",
                         "settings": {"auth": "noauth", "udp": udp, "ip": "127.0.0.1"}})
        outbounds.append(ob)
        rules.append({"inboundTag": [f"in{i}"], "outboundTag": f"p{i}"})
    return {"log": {"loglevel": "none"}, "inbounds": inbounds, "outbounds": outbounds,
            "routing": {"rules": rules}}


def _http_via_socks(port: int, timeout: float) -> float:
    """Миллисекунды на один GET через SOCKS5 (соединение + ответ)."""
    t0 = time.perf_counter()
    with socket.create_connection(("127.0.0.1", port), timeout) as s:
        s.settimeout(timeout)
        s.sendall(b"\x05\x01\x00")
        if s.recv(2) != b"\x05\x00":
            raise ConnectionError("socks")
        host = URL_HOST.encode()
        s.sendall(b"\x05\x01\x00\x03" + bytes([len(host)]) + host + struct.pack(">H", 80))
        rep = s.recv(10)
        if len(rep) < 2 or rep[1] != 0:
            raise ConnectionError("connect")
        s.sendall(f"GET {URL_PATH} HTTP/1.1\r\nHost: {URL_HOST}\r\nConnection: close\r\n\r\n".encode())
        head = s.recv(64)
        if not head.startswith(b"HTTP/1.1 204") and not head.startswith(b"HTTP/1.0 204"):
            raise ConnectionError("http")
    return (time.perf_counter() - t0) * 1000


def measure(port: int, timeout: float = 8) -> int | None:
    try:
        _http_via_socks(port, timeout)            # первый запрос «прогревает» соединение с сервером
        return round(_http_via_socks(port, timeout))
    except OSError:
        return None


def ping_servers(servers: list, on_result=None, workers: int = 12) -> dict[str, int | None]:
    """server_id -> задержка в мс или None. on_result(id, ms) вызывается по мере готовности."""
    if not servers:
        return {}
    ports = [free_port() for _ in servers]
    cfg = build_ping_config(servers, ports)
    paths.RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
    cfg_path = paths.RUNTIME_DIR / "ping.json"
    cfg_path.write_text(json.dumps(cfg, ensure_ascii=False), "utf-8")
    env = dict(os.environ, XRAY_LOCATION_ASSET=str(paths.XRAY_DIR))
    proc = subprocess.Popen([str(paths.XRAY_EXE), "run", "-c", str(cfg_path)], cwd=str(paths.XRAY_DIR), env=env,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            creationflags=subprocess.CREATE_NO_WINDOW)
    results: dict[str, int | None] = {}
    try:
        end = time.time() + 5
        while time.time() < end and proc.poll() is None:   # ждём, пока поднимутся входы
            try:
                socket.create_connection(("127.0.0.1", ports[-1]), 0.2).close()
                break
            except OSError:
                time.sleep(0.1)

        def one(i):
            ms = measure(ports[i]) if proc.poll() is None else None
            results[servers[i].id] = ms
            if on_result:
                on_result(servers[i].id, ms)

        with ThreadPoolExecutor(workers) as ex:
            list(ex.map(one, range(len(servers))))
    finally:
        proc.kill()
    return results
