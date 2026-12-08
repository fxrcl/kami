"""Игровой маршрутизатор («как ExitLag» на серверах подписки): трафик игры идёт через отдельный xray,
который видит игровые серверы, замеряет пинг до них напрямую и через каждый VPN-сервер и выбирает лучший путь.

Новые правила действуют на новые подключения: текущая сессия доигрывает по старому пути
(смена адреса посреди матча выкинула бы с сервера).
"""
import json
import logging
import os
import re
import socket
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from .. import paths
from . import a2s
from .ping import build_ping_config, main_outbound
from .xray import free_port

log = logging.getLogger("kami.game")

GAME_KEY = "game"
DIRECT = "direct"
SKIP_PORTS = {53, 80, 443, 3478, 3479, 123}           # DNS, веб, STUN, NTP — не игровые серверы
_ACCESS_RE = re.compile(r"accepted udp:(\d{1,3}(?:\.\d{1,3}){3}):(\d+)")


def out_tag(path: str) -> str:
    return "direct" if path == DIRECT else f"via-{path}"


def build_game_config(port: int, api_port: int, access_log: str, backends: dict[str, int],
                      default: str, per_dest: dict[str, str]) -> dict:
    """backends: server_id -> SOCKS-порт его xray; default: путь для новых серверов; per_dest: ip -> путь."""
    outbounds = [{"tag": "direct", "protocol": "freedom", "settings": {"domainStrategy": "AsIs"}}]
    for sid, bport in sorted(backends.items()):
        outbounds.append({"tag": out_tag(sid), "protocol": "socks",
                          "settings": {"servers": [{"address": "127.0.0.1", "port": bport}]}})
    return {
        "log": {"loglevel": "warning", "access": access_log},
        "api": {"tag": "api", "services": ["RoutingService", "HandlerService"]},
        "inbounds": [
            {"tag": "game-in", "listen": "127.0.0.1", "port": port, "protocol": "socks",
             "settings": {"auth": "noauth", "udp": True, "ip": "127.0.0.1"}},
            {"tag": "api-in", "listen": "127.0.0.1", "port": api_port, "protocol": "dokodemo-door",
             "settings": {"address": "127.0.0.1"}},
        ],
        "outbounds": outbounds,
        "routing": game_routing(backends, default, per_dest),
    }


def game_routing(backends: dict[str, int], default: str, per_dest: dict[str, str]) -> dict:
    ok = lambda p: p == DIRECT or p in backends                       # путь без бэкенда — напрямую
    rules = [{"inboundTag": ["api-in"], "outboundTag": "api"}]
    for ip, path in sorted(per_dest.items()):
        rules.append({"ip": [ip], "outboundTag": out_tag(path if ok(path) else DIRECT)})
    rules.append({"inboundTag": ["game-in"], "outboundTag": out_tag(default if ok(default) else DIRECT)})
    return {"domainStrategy": "AsIs", "rules": rules}


def parse_access(lines) -> list[tuple[str, int]]:
    """Игровые UDP-серверы из журнала доступа маршрутизатора (по порядку появления, без повторов)."""
    seen, out = set(), []
    for line in lines:
        m = _ACCESS_RE.search(line)
        if not m:
            continue
        ip, port = m.group(1), int(m.group(2))
        if port in SKIP_PORTS or ip.startswith(("127.", "0.")) or (ip, port) in seen:
            continue
        seen.add((ip, port))
        out.append((ip, port))
    return out


def choose(results: dict[str, int | None]) -> str | None:
    """Лучший путь. «Напрямую» остаётся, если проигрывает не больше 5 мс или 10% (лишний хоп без выгоды)."""
    ok = {p: ms for p, ms in results.items() if ms is not None}
    if not ok:
        return None
    best = min(ok, key=ok.get)
    d = ok.get(DIRECT)
    if d is not None and d <= ok[best] + max(5, ok[best] * 0.10):
        return DIRECT
    return best


def measure(ip: str, port: int, servers: list, workers: int = 12) -> tuple[dict[str, int | None], str]:
    """Пинг игрового сервера напрямую и через каждый сервер подписки (одним временным xray)."""
    servers = [s for s in servers if main_outbound(s.config)]
    ports = [free_port() for _ in servers]
    direct_port = free_port()
    cfg = build_ping_config(servers, ports, udp=True, direct_port=direct_port)
    paths.RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
    cfg_path = paths.RUNTIME_DIR / "game-measure.json"
    cfg_path.write_text(json.dumps(cfg, ensure_ascii=False), "utf-8")
    env = dict(os.environ, XRAY_LOCATION_ASSET=str(paths.XRAY_DIR))
    proc = subprocess.Popen([str(paths.XRAY_EXE), "run", "-c", str(cfg_path)], cwd=str(paths.XRAY_DIR), env=env,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            creationflags=subprocess.CREATE_NO_WINDOW)
    results: dict[str, int | None] = {}
    name = ""
    try:
        end = time.time() + 5
        while time.time() < end and proc.poll() is None:
            try:
                socket.create_connection(("127.0.0.1", direct_port), 0.2).close()
                break
            except OSError:
                time.sleep(0.1)
        jobs = [(DIRECT, direct_port)] + [(s.id, p) for s, p in zip(servers, ports)]

        def one(job):
            ms, nm = a2s.ping(ip, port, socks_port=job[1])
            return job[0], ms, nm

        with ThreadPoolExecutor(workers) as ex:
            for path, ms, nm in ex.map(one, jobs):
                results[path] = ms
                name = name or nm
    finally:
        proc.kill()
    return results, name


class GameRouter:
    """Отдельный xray для трафика игр. Состояние: какие серверы видели, замеры, выбранные пути."""

    def __init__(self, xray_mgr, servers_fn):
        self.xray = xray_mgr                  # XrayManager: запуск процессов и бэкендов серверов
        self.servers_fn = servers_fn          # () -> {server_id: Server}
        self.lock = threading.RLock()
        self.port = self.api_port = 0
        self.log_path = paths.RUNTIME_DIR / "game-access.log"
        self._offset = 0
        self.backends: dict[str, int] = {}
        self.default = DIRECT
        self.per_dest: dict[str, str] = {}
        self.dests: dict[str, dict] = {}      # "ip:port" -> {ip, port, name, results, choice, at, measuring}
        self.current: str | None = None       # последний сервер, к которому подключалась игра

    # ---------- процесс ----------
    def ensure(self) -> int:
        """Запускает маршрутизатор (если ещё не запущен) и возвращает его SOCKS-порт для TUN."""
        with self.lock:
            proc = self.xray.procs.get(GAME_KEY)
            if proc and proc[0].poll() is None:
                return self.port
            self.port, self.api_port = free_port(), free_port()
            paths.RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
            try:
                self.log_path.unlink()
            except OSError:
                pass
            self._offset = 0
            self.backends = self._live_backends()
            cfg = build_game_config(self.port, self.api_port, str(self.log_path), self.backends,
                                    self.default, self.per_dest)
            p = self.xray._spawn(GAME_KEY, cfg)
            self.xray.procs[GAME_KEY] = (p, self.port, "")
            log.info("игровой маршрутизатор на порту %d", self.port)
            return self.port

    def needed_servers(self) -> set[str]:
        """Серверы, через которые сейчас идут игровые пути (их бэкенды нельзя останавливать)."""
        with self.lock:
            return {p for p in [self.default, *self.per_dest.values()] if p != DIRECT}

    def _live_backends(self) -> dict[str, int]:
        servers = self.servers_fn()
        out = {}
        for sid in self.needed_servers():
            if sid in servers:
                try:
                    out[sid] = self.xray.ensure(servers[sid])
                except Exception:
                    log.exception("бэкенд %s", sid)
        return out

    def _push(self) -> None:
        """Применяет пути на лету: новые бэкенды — `api ado`, все правила — `api adrules` (замена набора)."""
        with self.lock:
            want = self._live_backends()
            new = {sid: port for sid, port in want.items() if self.backends.get(sid) != port}
            api = f"--server=127.0.0.1:{self.api_port}"
            ok = True
            if new:
                f = paths.RUNTIME_DIR / "game-outbounds.json"
                f.write_text(json.dumps({"outbounds": build_game_config(0, 0, "", new, DIRECT, {})["outbounds"][1:]}),
                             "utf-8")
                ok = _xray_api("ado", api, f)
            if ok:
                self.backends.update(new)
                f = paths.RUNTIME_DIR / "game-rules.json"
                f.write_text(json.dumps({"routing": game_routing(self.backends, self.default, self.per_dest)}), "utf-8")
                ok = _xray_api("adrules", api, f)
            if not ok:   # API не ответил — перезапуск (текущая игровая сессия переподключится)
                log.warning("API игрового маршрутизатора не ответил — перезапуск")
                proc = self.xray.procs.pop(GAME_KEY, None)
                if proc:
                    proc[0].kill()
                self.ensure()

    # ---------- наблюдение и замеры ----------
    def poll(self) -> None:
        """Читает новые строки журнала; новый игровой сервер — замер в фоне."""
        try:
            with open(self.log_path, "r", encoding="utf-8", errors="replace") as f:
                f.seek(self._offset)
                lines = f.readlines()
                self._offset = f.tell()
        except OSError:
            return
        for ip, port in parse_access(lines):
            key = f"{ip}:{port}"
            with self.lock:
                self.current = key
                d = self.dests.get(key)
                fresh = d and (d.get("measuring") or time.time() - d.get("at", 0) < 600)
                if fresh:
                    continue
                # путь, по которому сейчас идёт эта сессия: если замер выберет другой — нужно переподключиться
                session = self.per_dest.get(ip, self.default)
                self.dests[key] = {"ip": ip, "port": port, "name": (d or {}).get("name", ""), "results": {},
                                   "choice": (d or {}).get("choice"), "session": session,
                                   "at": time.time(), "measuring": True}
            threading.Thread(target=self.remeasure, args=(key,), daemon=True).start()

    def remeasure(self, key: str) -> None:
        with self.lock:
            d = self.dests.get(key)
            if not d:
                return
            d["measuring"] = True
        try:
            results, name = measure(d["ip"], d["port"], list(self.servers_fn().values()))
        except Exception:
            log.exception("замер %s", key)
            results, name = {}, ""
        best = choose(results)
        with self.lock:
            d.update(results=results, name=name or d.get("name", ""), choice=best, at=time.time(), measuring=False)
            if best:
                self.per_dest[d["ip"]] = best
                self.default = best           # следующий незнакомый сервер, скорее всего, в том же регионе
        log.info("игровой сервер %s (%s): %s -> %s", key, name, results, best)
        if best and self.xray.procs.get(GAME_KEY):
            try:
                self._push()
            except Exception:
                log.exception("применение путей")

    def state(self) -> dict:
        with self.lock:
            return {"current": self.current, "default": self.default,
                    "dests": {k: {kk: vv for kk, vv in v.items()} for k, v in self.dests.items()},
                    "running": bool(self.xray.procs.get(GAME_KEY))}


def _xray_api(cmd: str, server_arg: str, path) -> bool:
    try:
        r = subprocess.run([str(paths.XRAY_EXE), "api", cmd, server_arg, str(path)], capture_output=True, text=True,
                           timeout=10, creationflags=subprocess.CREATE_NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired):
        return False
    if r.returncode != 0:
        log.warning("xray api %s: %s", cmd, (r.stdout + r.stderr).strip()[:300])
    return r.returncode == 0
