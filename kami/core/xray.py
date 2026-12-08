"""Запуск xray.exe: по одному процессу на используемый сервер, у каждого свой SOCKS-порт."""
import copy
import ctypes
import hashlib
import json
import logging
import os
import socket
import subprocess
import threading
import time
from ctypes import wintypes

from .. import paths

log = logging.getLogger("kami.xray")
INBOUND_TAG = "socks"


def build_config(server_config: dict, socks_port: int) -> dict:
    """Конфиг сервера как есть, но inbounds заменены одним локальным SOCKS."""
    cfg = copy.deepcopy(server_config)
    sniffing = {"enabled": True, "destOverride": ["http", "tls", "quic"], "routeOnly": False}
    for ib in cfg.get("inbounds") or []:
        if ib.get("protocol") == "socks" and ib.get("sniffing"):
            sniffing = ib["sniffing"]
            break
    cfg["inbounds"] = [{
        "tag": INBOUND_TAG, "listen": "127.0.0.1", "port": socks_port, "protocol": "socks",
        "settings": {"auth": "noauth", "udp": True, "ip": "127.0.0.1"}, "sniffing": sniffing,
    }]
    cfg["log"] = {"loglevel": "warning"}
    cfg.pop("meta", None)
    cfg.pop("remarks", None)
    return cfg


TUN_NAME = "Kami"
TUN_DNS = ("1.1.1.1", "8.8.8.8")


def process_names(names) -> list[str]:
    """Имена для правила process: как есть и без .exe (правило чувствительно к регистру)."""
    out: list[str] = []
    for n in names:
        for v in (n, n[:-4] if n.lower().endswith(".exe") else n):
            if v not in out:
                out.append(v)
    return out


def physical_interface() -> str:
    """Имя физического адаптера с маршрутом по умолчанию (не TUN других VPN, не Radmin и т.п.)."""
    ps = ("$r = Get-NetRoute -DestinationPrefix 0.0.0.0/0 -ErrorAction SilentlyContinue | Sort-Object RouteMetric;"
          "$p = Get-NetAdapter -Physical | Where-Object Status -eq Up;"
          "foreach ($x in $r) { $a = $p | Where-Object ifIndex -eq $x.ifIndex; if ($a) { $a.Name; break } }")
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True,
                             timeout=15, creationflags=subprocess.CREATE_NO_WINDOW).stdout.strip()
        return out.splitlines()[0] if out else "auto"
    except Exception:
        return "auto"


def native_ipv6(interface: str) -> bool:
    """Есть ли у физического адаптера настоящий глобальный IPv6 (не Teredo, не ULA, не link-local)."""
    if not interface or interface == "auto":
        return False
    ps = (f"Get-NetIPAddress -InterfaceAlias '{interface}' -AddressFamily IPv6 -ErrorAction SilentlyContinue | "
          "Where-Object { $_.PrefixOrigin -in 'RouterAdvertisement','Dhcp','Manual' -and $_.IPAddress -match '^[23]' } | "
          "Select-Object -First 1 -ExpandProperty IPAddress")
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True,
                             timeout=15, creationflags=subprocess.CREATE_NO_WINDOW).stdout.strip()
        return bool(out)
    except Exception:
        return False


def build_tun_config(routes: dict[str, tuple[int, list[str]]], interface: str = "auto",
                     default: str | None = None, ipv6: bool = True, api_port: int | None = None,
                     sites: list[tuple[list[str], str | None]] | None = None,
                     zapret: dict | None = None) -> dict:
    """Фронт: TUN на весь трафик, процессы из routes -> SOCKS своего xray, остальное напрямую.

    routes: server_id -> (socks_port, [имена exe])
    """
    outbounds = [{"tag": "direct", "protocol": "freedom", "settings": {"domainStrategy": "AsIs"}},
                 {"tag": "block", "protocol": "blackhole"}]
    rules = [{"process": ["self/", "xray/"], "outboundTag": "direct"}]
    if api_port:  # API для замены правил на лету, без перезапуска TUN
        rules.insert(0, {"inboundTag": ["api-in"], "outboundTag": "api"})
    # сайты: сначала блокировки, потом «через VPN» (важнее правил программ)
    sites = sites or []
    for domains, sid in sites:
        if sid is None:
            rules.append({"domain": list(domains), "outboundTag": "block"})
    for domains, sid in sites:
        if sid is not None and sid in routes:
            rules.append({"domain": list(domains), "outboundTag": f"srv-{sid}"})
    # сайты zapret — напрямую: их обработает сам zapret на сетевой карте (свои правила сайтов главнее)
    if zapret:
        if zapret.get("domains"):
            rules.append({"domain": list(zapret["domains"]), "outboundTag": "direct"})
        if zapret.get("ips"):
            rules.append({"ip": list(zapret["ips"]), "outboundTag": "direct"})
        if zapret.get("udp_ports"):
            rules.append({"network": "udp", "port": zapret["udp_ports"], "outboundTag": "direct"})
    for sid, (port, names) in sorted(routes.items()):
        tag = f"srv-{sid}"
        outbounds.append({"tag": tag, "protocol": "socks",
                          "settings": {"servers": [{"address": "127.0.0.1", "port": port}]}})
        if names:
            rules.append({"process": process_names(names), "outboundTag": tag})
    # половинки вместо /0: более узкий префикс всегда главнее основного маршрута.
    # IPv6 — только при настоящем IPv6 у физического адаптера: иначе Windows начинает отдавать программам
    # IPv6-адреса, а «напрямую» по IPv6 выйти некуда — сайты рвутся на TLS (баг с Chrome).
    tun_settings = {"name": TUN_NAME, "mtu": 1500,
                    "gateway": ["172.19.77.1/30"] + (["fdfe:dcba:9877::1/126"] if ipv6 else []),
                    "autoSystemRoutingTable": ["0.0.0.0/1", "128.0.0.0/1"] + (["::/1", "8000::/1"] if ipv6 else []),
                    "autoOutboundsInterface": interface}
    if default in routes:  # режим «весь ПК»: всё, что не попало в правила программ, — через этот сервер
        rules.append({"network": "tcp,udp", "outboundTag": f"srv-{default}"})
        # DNS тоже через VPN: свои DNS на адаптере Kami, запросы мимо туннеля блокирует WFP (снимается при выходе xray)
        tun_settings["dns"] = list(TUN_DNS)
        tun_settings["autoSystemWfpBlockLeak"] = ["dns"]
    cfg = {
        "log": {"loglevel": "warning"},
        "inbounds": [{
            "tag": "tun", "protocol": "tun",
            "settings": tun_settings,
            "sniffing": {"enabled": True, "destOverride": ["http", "tls", "quic"], "routeOnly": True},
        }],
        "outbounds": outbounds,
        "routing": {"domainStrategy": "AsIs", "rules": rules},
    }
    if api_port:
        cfg["api"] = {"tag": "api", "services": ["RoutingService"]}
        cfg["inbounds"].append({"tag": "api-in", "listen": "127.0.0.1", "port": api_port,
                                "protocol": "dokodemo-door", "settings": {"address": "127.0.0.1"}})
    return cfg


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


# ---------- Job Object: xray умирает вместе с kami, даже при падении ----------

class _JobLimits(ctypes.Structure):
    _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                ("SchedulingClass", wintypes.DWORD)]


class _JobExtLimits(ctypes.Structure):
    _fields_ = [("Basic", _JobLimits), ("IoInfo", ctypes.c_uint64 * 6),
                ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]


def _make_job():
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateJobObjectW.restype = wintypes.HANDLE
    job = k32.CreateJobObjectW(None, None)
    info = _JobExtLimits()
    info.Basic.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    k32.SetInformationJobObject(wintypes.HANDLE(job), 9, ctypes.byref(info), ctypes.sizeof(info))
    return k32, job



TUN_KEY = "tun"


class XrayManager:
    """Процессы xray: по одному на используемый сервер (SOCKS) + один TUN-фронт."""

    def __init__(self):
        self.lock = threading.RLock()
        self.procs: dict[str, tuple[subprocess.Popen, int, str]] = {}  # key -> (proc, port, cfg_hash)
        self._iface = ""
        self._ipv6 = False
        self._tun_struct = ""
        try:
            self._k32, self._job = _make_job()
        except Exception:
            self._k32 = self._job = None

    def _spawn(self, key: str, cfg: dict) -> subprocess.Popen:
        paths.RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
        cfg_path = paths.RUNTIME_DIR / f"{key}.json"
        cfg_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=1), "utf-8")
        env = dict(os.environ, XRAY_LOCATION_ASSET=str(paths.XRAY_DIR))  # geosite.dat для правил сайтов
        proc = subprocess.Popen(
            [str(paths.XRAY_EXE), "run", "-c", str(cfg_path)], cwd=str(paths.XRAY_DIR), env=env,
            stdout=subprocess.DEVNULL, stderr=open(paths.RUNTIME_DIR / f"{key}.log", "wb"),
            creationflags=subprocess.CREATE_NO_WINDOW)
        if self._job:
            self._k32.AssignProcessToJobObject(wintypes.HANDLE(self._job), wintypes.HANDLE(int(proc._handle)))
        return proc

    def ensure(self, server) -> int:
        """Запускает xray для сервера (если ещё нет или конфиг изменился), возвращает SOCKS-порт."""
        h = _hash(server.config)
        with self.lock:
            cur = self.procs.get(server.id)
            if cur and cur[0].poll() is None and cur[2] == h:
                return cur[1]
            if cur:
                _kill(cur[0])
            port = free_port()
            proc = self._spawn(server.id, build_config(server.config, port))
            self.procs[server.id] = (proc, port, h)
            log.info("xray %s (%s) на порту %d", server.name, server.id, port)
            _wait_port(port, proc, server.id)
            return port

    def apply_tun(self, routes: dict[str, tuple[int, list[str]]], default: str | None = None,
                  sites: list[tuple[list[str], str | None]] | None = None, zapret: dict | None = None) -> None:
        """Перезапускает TUN-фронт под новые правила; без правил TUN выключен."""
        with self.lock:
            cur = self.procs.get(TUN_KEY)
            if not routes:
                if cur:
                    _kill(self.procs.pop(TUN_KEY)[0])
                    log.info("TUN выключен")
                self._iface = ""  # сеть могла смениться — при следующем включении определим заново
                return
            if not self._iface:
                self._iface = physical_interface()
                self._ipv6 = native_ipv6(self._iface)
                log.info("физический адаптер: %s, свой IPv6: %s", self._iface, self._ipv6)
            alive = bool(cur and cur[0].poll() is None)
            api_port = cur[1] if alive and cur[1] else free_port()
            cfg = build_tun_config(routes, self._iface, default, self._ipv6, api_port, sites, zapret)
            h = _hash(cfg)
            struct = _hash({k: v for k, v in cfg.items() if k != "routing"})
            if alive and cur[2] == h:
                return
            if alive and struct == self._tun_struct and self._push_rules(api_port, cfg["routing"]):
                self.procs[TUN_KEY] = (cur[0], api_port, h)   # поменялись только правила — без обрыва связи
                log.info("правила TUN обновлены на лету")
                return
            if cur:
                _kill(cur[0])
                time.sleep(0.3)  # дать Windows удалить старый адаптер
            proc = self._spawn(TUN_KEY, cfg)
            self.procs[TUN_KEY] = (proc, api_port, h)
            self._tun_struct = struct
            time.sleep(1.0)
            if proc.poll() is not None:
                self.procs.pop(TUN_KEY, None)
                raise RuntimeError("TUN не запустился: " + _tail(TUN_KEY))
            log.info("TUN запущен: %s", {k: v[1] for k, v in routes.items()})

    def _push_rules(self, api_port: int, routing: dict) -> bool:
        """Заменяет все правила маршрутизации TUN через API xray (без -append — набор целиком)."""
        path = paths.RUNTIME_DIR / "tun-rules.json"
        path.write_text(json.dumps({"routing": routing}, ensure_ascii=False), "utf-8")
        try:
            r = subprocess.run([str(paths.XRAY_EXE), "api", "adrules", f"--server=127.0.0.1:{api_port}", str(path)],
                               capture_output=True, text=True, timeout=10, creationflags=subprocess.CREATE_NO_WINDOW)
        except (OSError, subprocess.TimeoutExpired) as e:
            log.warning("API правил недоступен: %s", e)
            return False
        if r.returncode != 0:
            log.warning("adrules: %s", (r.stdout + r.stderr).strip()[:300])
        return r.returncode == 0

    def sync(self, used_ids: set[str]) -> None:
        """Останавливает xray серверов, которые больше не используются."""
        with self.lock:
            for key in [k for k in self.procs if k != TUN_KEY and k not in used_ids]:
                _kill(self.procs.pop(key)[0])

    def running(self) -> set[str]:
        with self.lock:
            return {k for k, (p, _, _) in self.procs.items() if p.poll() is None}

    def stop_all(self) -> None:
        with self.lock:
            for key in list(self.procs):
                _kill(self.procs.pop(key)[0])


def _hash(obj) -> str:
    return hashlib.sha1(json.dumps(obj, sort_keys=True).encode()).hexdigest()


def _kill(proc: subprocess.Popen) -> None:
    try:
        proc.kill()
        proc.wait(3)
    except Exception:
        pass


def _tail(key: str, n: int = 400) -> str:
    try:
        return (paths.RUNTIME_DIR / f"{key}.log").read_text("utf-8", "replace")[-n:].strip()
    except OSError:
        return ""


def _wait_port(port: int, proc: subprocess.Popen, key: str, timeout: float = 5) -> None:
    end = time.time() + timeout
    while time.time() < end and proc.poll() is None:
        try:
            with socket.create_connection(("127.0.0.1", port), 0.2):
                return
        except OSError:
            time.sleep(0.05)
    if proc.poll() is not None:
        raise RuntimeError("xray не запустился: " + _tail(key))