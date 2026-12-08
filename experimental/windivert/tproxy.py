"""Прозрачный TCP-прокси: принимает «отражённые» соединения и шлёт их в нужный xray через SOCKS5."""
import asyncio
import logging
import socket
import struct
import threading
from typing import Callable

log = logging.getLogger("kami.tproxy")


class TransparentProxy:
    def __init__(self, lookup: Callable, socks_port_for: Callable[[str], int]):
        self.lookup = lookup                    # (ip_bytes, port) -> Flow | None
        self.socks_port_for = socks_port_for    # server_id -> порт xray (может запускать xray)
        self.port = 0
        self.loop: asyncio.AbstractEventLoop | None = None
        self._ready = threading.Event()

    def start(self) -> int:
        threading.Thread(target=self._run, daemon=True, name="tproxy").start()
        self._ready.wait(10)
        return self.port

    def _run(self) -> None:
        self.loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self.loop)

        async def main():
            srv = await asyncio.start_server(self._handle, "0.0.0.0", 0, backlog=1024)
            self.port = srv.sockets[0].getsockname()[1]
            self._ready.set()
            await srv.serve_forever()

        self.loop.run_until_complete(main())

    async def _handle(self, cr: asyncio.StreamReader, cw: asyncio.StreamWriter) -> None:
        ip, port = cw.get_extra_info("peername")[:2]
        flow = self.lookup(socket.inet_aton(ip), port)
        if flow is None:                         # чужие подключения не обслуживаем
            cw.close()
            return
        dst = socket.inet_ntoa(flow.dst_ip)
        try:
            sport = await self.loop.run_in_executor(None, self.socks_port_for, flow.server_id)
            sr, sw = await asyncio.wait_for(asyncio.open_connection("127.0.0.1", sport), 10)
            sw.write(b"\x05\x01\x00")
            if await sr.readexactly(2) != b"\x05\x00":
                raise ConnectionError("socks auth")
            sw.write(b"\x05\x01\x00\x01" + flow.dst_ip + struct.pack(">H", flow.dst_port))
            rep = await asyncio.wait_for(sr.readexactly(10), 30)
            if rep[1] != 0:
                raise ConnectionError(f"socks rep {rep[1]}")
        except Exception as e:
            log.debug("%s:%d через %s: %s", dst, flow.dst_port, flow.server_id, e)
            cw.close()
            return
        await asyncio.gather(_pipe(cr, sw), _pipe(sr, cw))
        cw.close()
        sw.close()


async def _pipe(r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
    try:
        while data := await r.read(65536):
            w.write(data)
            await w.drain()
    except Exception:
        pass
    finally:
        try:
            if w.can_write_eof():
                w.write_eof()
            else:
                w.close()
        except Exception:
            w.close()
