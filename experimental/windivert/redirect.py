"""Перенаправление TCP выбранных процессов на локальный прозрачный прокси (NAT «отражением»).

Исходящий пакет клиента  A:p -> S:q  превращается во входящий  A:p -> A:PROXY,
ответ прокси  A:PROXY -> A:p  превращается в  S:q -> A:p.  Так приложение думает,
что говорит с сервером S, а на деле говорит с нашим прокси, который знает S по NAT-таблице.
"""
import logging
import threading
import time
from dataclasses import dataclass
from typing import Callable

from . import netinfo
from .windivert import ADDR_SIZE, Handle

log = logging.getLogger("kami.redirect")

FIN, SYN, RST, ACK = 0x01, 0x02, 0x04, 0x10


@dataclass
class Flow:
    dst_ip: bytes
    dst_port: int
    server_id: str
    pid: int
    last: float
    closed: float = 0.0


class Redirector:
    def __init__(self, resolve: Callable[[int], str | None], proxy_port: int):
        self.resolve = resolve            # pid -> server_id | None
        self.proxy_port = proxy_port
        self.nat: dict[tuple[bytes, int], Flow] = {}
        self._req = self._resp = None
        self._threads: list[threading.Thread] = []
        self.running = False

    # ---------- жизненный цикл ----------
    def start(self) -> None:
        if self.running:
            return
        p = self.proxy_port
        # IPv4: всё исходящее TCP (кроме loopback); IPv6: только SYN, чтобы блокировать назначенные процессы
        self._req = Handle(f"outbound and !loopback and tcp and tcp.SrcPort != {p} and "
                           f"(ip or (ipv6 and tcp.Syn and !tcp.Ack))")
        self._resp = Handle(f"outbound and ip and tcp.SrcPort == {p}")
        self.running = True
        self._threads = [threading.Thread(target=self._loop, args=(self._req, self._on_request), daemon=True),
                         threading.Thread(target=self._loop, args=(self._resp, self._on_response), daemon=True),
                         threading.Thread(target=self._gc, daemon=True)]
        for t in self._threads:
            t.start()
        log.info("перехват включён, прокси :%d", p)

    def stop(self) -> None:
        if not self.running:
            return
        self.running = False
        for h in (self._req, self._resp):
            try:
                h.close()
            except Exception:
                pass
        self.nat.clear()
        log.info("перехват выключен")

    def lookup(self, ip: bytes, port: int) -> Flow | None:
        return self.nat.get((ip, port))

    def forget_pid(self, pid: int) -> None:
        for k in [k for k, f in self.nat.items() if f.pid == pid]:
            self.nat.pop(k, None)

    # ---------- обработка пакетов ----------
    def _loop(self, h: Handle, fn) -> None:
        while self.running:
            try:
                length, count = h.recv()
            except OSError:
                if self.running:
                    log.exception("recv")
                    time.sleep(0.1)
                continue
            try:
                fn(h, length, count)
            except Exception:
                log.exception("обработка пакетов")
                h.send(h.pkt, length, h.addr, count)  # не теряем пакеты при ошибке

    @staticmethod
    def _split(h: Handle, length: int, count: int):
        pv, off = h.pv, 0
        for i in range(count):
            if off >= length:
                break
            if pv[off] >> 4 == 4:
                plen = (pv[off + 2] << 8) | pv[off + 3]
            else:
                plen = 40 + ((pv[off + 4] << 8) | pv[off + 5])
            yield i, off, plen
            off += plen

    def _on_request(self, h: Handle, length: int, count: int) -> None:
        pv, av, now = h.pv, h.av, time.monotonic()
        drop: list[int] = []
        for i, off, plen in self._split(h, length, count):
            if pv[off] >> 4 == 6:
                # IPv6 SYN: назначенным процессам не даём уйти мимо прокси -> откат на IPv4
                tcp = off + 40
                sport = (pv[tcp] << 8) | pv[tcp + 1]
                pid = netinfo.pid_for_port(sport, ipv6=True)
                if pid and self.resolve(pid):
                    drop.append(i)
                continue
            ihl = (pv[off] & 0x0F) * 4
            tcp = off + ihl
            src = bytes(pv[off + 12:off + 16])
            sport = (pv[tcp] << 8) | pv[tcp + 1]
            flags = pv[tcp + 13]
            key = (src, sport)
            if flags & SYN and not flags & ACK:
                pid = netinfo.pid_for_port(sport)
                sid = self.resolve(pid) if pid else None
                if sid:
                    self.nat[key] = Flow(bytes(pv[off + 16:off + 20]), (pv[tcp + 2] << 8) | pv[tcp + 3], sid, pid, now)
                else:
                    self.nat.pop(key, None)
                    continue
            f = self.nat.get(key)
            if f is None or bytes(pv[off + 16:off + 20]) != f.dst_ip:
                continue
            f.last = now
            if flags & (FIN | RST) and not f.closed:
                f.closed = now
            pv[off + 16:off + 20] = src                       # dst = свой же адрес
            pv[tcp + 2] = self.proxy_port >> 8                 # dport = прокси
            pv[tcp + 3] = self.proxy_port & 0xFF
            a = i * ADDR_SIZE
            av[a + 10] &= ~0x02                                # Outbound = 0 -> входящий
            h.checksums(off, plen, a)
        self._send(h, length, count, drop)

    def _on_response(self, h: Handle, length: int, count: int) -> None:
        pv = h.pv
        for i, off, plen in self._split(h, length, count):
            if pv[off] >> 4 != 4:
                continue
            tcp = off + (pv[off] & 0x0F) * 4
            key = (bytes(pv[off + 16:off + 20]), (pv[tcp + 2] << 8) | pv[tcp + 3])
            f = self.nat.get(key)
            if f is None:
                continue
            if pv[tcp + 13] & (FIN | RST) and not f.closed:
                f.closed = time.monotonic()
            pv[off + 12:off + 16] = f.dst_ip                   # src = настоящий сервер
            pv[tcp] = f.dst_port >> 8
            pv[tcp + 1] = f.dst_port & 0xFF
            h.checksums(off, plen, i * ADDR_SIZE)
        self._send(h, length, count, [])

    @staticmethod
    def _send(h: Handle, length: int, count: int, drop: list[int]) -> None:
        if not drop:
            h.send(h.pkt, length, h.addr, count)
            return
        pkts, addrs, n = [], [], 0
        dropset = set(drop)
        for i, off, plen in Redirector._split(h, length, count):
            if i in dropset:
                continue
            pkts.append(bytes(h.pv[off:off + plen]))
            addrs.append(bytes(h.av[i * ADDR_SIZE:(i + 1) * ADDR_SIZE]))
            n += 1
        if n:
            data, ad = b"".join(pkts), b"".join(addrs)
            h.send(data, len(data), ad, n)

    def _gc(self) -> None:
        while self.running:
            time.sleep(15)
            now = time.monotonic()
            for k, f in list(self.nat.items()):
                if (f.closed and now - f.closed > 60) or now - f.last > 3 * 3600:
                    self.nat.pop(k, None)
