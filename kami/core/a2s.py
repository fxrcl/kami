"""Пинг игровых серверов Valve (CS2 и др.) запросом A2S_INFO — напрямую или через SOCKS5 (UDP ASSOCIATE)."""
import ipaddress
import socket
import struct
import time

QUERY = b"\xff\xff\xff\xffTSource Engine Query\x00"
S2C_CHALLENGE, S2A_INFO = 0x41, 0x49


def info_request(challenge: bytes = b"") -> bytes:
    return QUERY + challenge


def parse_reply(data: bytes) -> tuple[str, bytes | str]:
    """('challenge', 4 байта) или ('info', имя сервера)."""
    if len(data) < 5 or data[:4] != b"\xff\xff\xff\xff":
        raise ValueError("не ответ A2S")
    kind = data[4]
    if kind == S2C_CHALLENGE and len(data) >= 9:
        return "challenge", data[5:9]
    if kind == S2A_INFO:
        name = data[6:].split(b"\x00", 1)[0].decode("utf-8", "replace")
        return "info", name
    raise ValueError(f"неизвестный ответ A2S 0x{kind:02x}")


# ---------- SOCKS5 UDP: заголовок RSV(2) FRAG(1) ATYP ADDR PORT ----------

def socks_udp_wrap(ip: str, port: int, payload: bytes) -> bytes:
    addr = ipaddress.ip_address(ip)
    atyp = b"\x01" if addr.version == 4 else b"\x04"
    return b"\x00\x00\x00" + atyp + addr.packed + struct.pack(">H", port) + payload


def socks_udp_unwrap(data: bytes) -> bytes:
    if len(data) < 10 or data[2] != 0:
        raise ValueError("плохой SOCKS5 UDP-пакет")
    atyp = data[3]
    if atyp == 1:
        return data[10:]
    if atyp == 4:
        return data[22:]
    if atyp == 3:
        return data[7 + data[4]:]
    raise ValueError("плохой тип адреса")


class _Socks5Udp:
    """UDP через SOCKS5: держит TCP-управляющее соединение, шлёт датаграммы на выданный relay."""

    def __init__(self, socks_port: int, timeout: float):
        self.ctl = socket.create_connection(("127.0.0.1", socks_port), timeout)
        self.ctl.settimeout(timeout)
        self.ctl.sendall(b"\x05\x01\x00")
        if self.ctl.recv(2) != b"\x05\x00":
            raise ConnectionError("socks auth")
        self.udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.udp.bind(("127.0.0.1", 0))
        self.udp.settimeout(timeout)
        lport = self.udp.getsockname()[1]
        self.ctl.sendall(b"\x05\x03\x00\x01" + socket.inet_aton("127.0.0.1") + struct.pack(">H", lport))
        rep = self.ctl.recv(64)
        if len(rep) < 10 or rep[1] != 0:
            raise ConnectionError("socks udp associate")
        rport = struct.unpack(">H", rep[8:10])[0]
        rhost = socket.inet_ntoa(rep[4:8])
        self.relay = ("127.0.0.1" if rhost in ("0.0.0.0", "") else rhost, rport)

    def send(self, ip, port, payload):
        self.udp.sendto(socks_udp_wrap(ip, port, payload), self.relay)

    def recv(self) -> bytes:
        return socks_udp_unwrap(self.udp.recv(2048))

    def close(self):
        for s in (self.udp, self.ctl):
            try:
                s.close()
            except OSError:
                pass


class _Direct:
    def __init__(self, timeout: float):
        self.udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.udp.settimeout(timeout)

    def send(self, ip, port, payload):
        self.udp.sendto(payload, (ip, port))

    def recv(self) -> bytes:
        return self.udp.recv(2048)

    def close(self):
        self.udp.close()


def _rtt(chan, ip: str, port: int) -> tuple[float, str]:
    """Один обмен A2S с учётом challenge: (мс до ответа сервера, имя сервера)."""
    t0 = time.perf_counter()
    chan.send(ip, port, info_request())
    kind, val = parse_reply(chan.recv())
    rtt = (time.perf_counter() - t0) * 1000           # challenge — тоже полный круг до сервера
    if kind == "challenge":
        chan.send(ip, port, info_request(val))
        kind, val = parse_reply(chan.recv())
    return rtt, val if kind == "info" else ""


def ping(ip: str, port: int, socks_port: int | None = None, tries: int = 3,
         timeout: float = 2.5) -> tuple[int | None, str]:
    """Пинг игрового сервера в мс (минимум из попыток, первая «прогревает» путь) и его имя."""
    try:
        chan = _Socks5Udp(socks_port, timeout) if socks_port else _Direct(timeout)
    except OSError:
        return None, ""
    rtts, name = [], ""
    try:
        for _ in range(tries):
            try:
                rtt, nm = _rtt(chan, ip, port)
            except (OSError, ValueError):
                continue
            rtts.append(rtt)
            name = name or nm
    finally:
        chan.close()
    if len(rtts) > 1:
        rtts = rtts[1:]                               # первая попытка включает установку туннеля
    return (round(min(rtts)) if rtts else None), name
