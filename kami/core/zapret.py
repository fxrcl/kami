"""Совместная работа с zapret (winws / winws2).

1. Сайты из списков zapret Kami пускает напрямую — их обработает сам zapret, а не VPN.
2. zapret должен работать только на сетевой карте (--wf-iface): иначе его поддельные пакеты
   попадают в туннель Kami и портят соединения (YouTube, Discord).
"""
import ctypes
import ipaddress
import logging
import re
import subprocess
import time
from ctypes import wintypes
from dataclasses import dataclass, field
from pathlib import Path

log = logging.getLogger("kami.zapret")
NO_WINDOW = subprocess.CREATE_NO_WINDOW
SERVICE = "zapret"
_DOMAIN_RE = re.compile(r"^[a-z0-9_-]+(\.[a-z0-9_-]+)+$")
_PLACEHOLDERS = {"domain.example.abc"}
_MAX_IPS = 5000


@dataclass
class ZapretInfo:
    cmdline: str
    exe: str
    iface: int | None                       # значение --wf-iface, если задано
    domains: list[str] = field(default_factory=list)   # правила Xray: domain:x / full:x
    ips: list[str] = field(default_factory=list)
    udp_ports: str = ""                     # UDP-порты кроме 443 (голос Discord и т.п.)
    service: bool = False                   # запущен как служба (её можно перенастроить)


def split_cmdline(cmd: str) -> list[str]:
    """Разбор командной строки так же, как это делает Windows (CommandLineToArgvW)."""
    fn = ctypes.windll.shell32.CommandLineToArgvW
    fn.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_int)]
    fn.restype = ctypes.POINTER(wintypes.LPWSTR)
    n = ctypes.c_int()
    argv = fn(cmd, ctypes.byref(n))
    try:
        return [argv[i] for i in range(n.value)]
    finally:
        ctypes.windll.kernel32.LocalFree(argv)


def _opt(arg: str, args: list[str], i: int, name: str) -> tuple[str | None, int]:
    """Значение опции в формах --name=value и --name value."""
    if arg.startswith(name + "="):
        return arg[len(name) + 1:], i
    if arg == name and i + 1 < len(args):
        return args[i + 1], i + 1
    return None, i


def _read_lines(path: Path) -> list[str]:
    try:
        text = path.read_text("utf-8", "replace")
    except OSError:
        return []
    return [ln.split("#", 1)[0].strip().lower() for ln in text.splitlines() if ln.split("#", 1)[0].strip()]


def _domain_rule(d: str) -> str | None:
    exact = d.startswith("^")              # в zapret «^» — без поддоменов
    d = d.lstrip("^").strip(".")
    if d in _PLACEHOLDERS or not _DOMAIN_RE.match(d):
        return None
    return f"full:{d}" if exact else f"domain:{d}"


def _udp_ports(spec: str) -> str:
    parts = [p.strip() for p in spec.split(",") if p.strip() and p.strip() not in ("443",)]
    return ",".join(parts)


def parse_cmdline(cmd: str) -> ZapretInfo:
    if not cmd or not cmd.strip():
        raise ValueError("пустая командная строка zapret")
    args = split_cmdline(cmd)
    exe = args[0] if args else ""
    base = Path(exe).parent                 # winws запускается с --chdir в папку bin: пути относительно неё
    resolve = lambda p: (base / p).resolve() if not Path(p).is_absolute() else Path(p)
    hostlists, excl, ipsets, inline, udp, iface = [], [], [], [], "", None
    i = 1
    while i < len(args):
        a = args[i]
        for name, bucket in (("--hostlist", hostlists), ("--hostlist-exclude", excl), ("--ipset", ipsets)):
            v, i2 = _opt(a, args, i, name)
            if v is not None:
                bucket.append(resolve(v.strip('"')))
                i = i2
                break
        else:
            v, i2 = _opt(a, args, i, "--hostlist-domains")
            if v is not None:
                inline += [d.strip().lower() for d in v.split(",") if d.strip()]
                i = i2
            else:
                for name in ("--wf-udp-out", "--wf-udp"):
                    v, i2 = _opt(a, args, i, name)
                    if v is not None:
                        udp, i = _udp_ports(v), i2
                        break
                v, i2 = _opt(a, args, i, "--wf-iface")
                if v is not None:
                    try:
                        iface = int(v.split(".")[0])
                    except ValueError:
                        pass
                    i = i2
        i += 1
    excluded = {d.lstrip("^") for p in excl for d in _read_lines(p)}
    domains: list[str] = []
    for d in [ln for p in hostlists for ln in _read_lines(p)] + inline:
        rule = _domain_rule(d)
        if rule and d.lstrip("^") not in excluded and rule not in domains:
            domains.append(rule)
    ips: list[str] = []
    for p in ipsets:
        for ln in _read_lines(p):
            try:
                net = ipaddress.ip_network(ln, strict=False)
            except ValueError:
                continue
            if net.subnet_of(ipaddress.ip_network("203.0.113.0/24")) if net.version == 4 else False:
                continue                     # заглушка TEST-NET-3 из пустых списков zapret
            if str(net) not in ips:
                ips.append(str(net))
            if len(ips) >= _MAX_IPS:
                break
    return ZapretInfo(cmdline=cmd, exe=exe, iface=iface, domains=domains, ips=ips, udp_ports=udp)


def without_iface(cmd: str) -> str:
    return re.sub(r"\s--wf-iface(=|\s+)\S+", "", cmd)


def with_iface(cmd: str, ifindex: int) -> str:
    """Та же командная строка, но с --wf-iface=N сразу после пути к exe (старое значение заменяется)."""
    cmd = without_iface(cmd)
    m = re.match(r'\s*("[^"]+"|\S+)', cmd)
    if not m:
        raise ValueError("не удалось разобрать командную строку zapret")
    return f"{m.group(1)} --wf-iface={ifindex}{cmd[m.end():]}"


# ---------- система ----------

def _ps(script: str, timeout: int = 20) -> str:
    r = subprocess.run(["powershell", "-NoProfile", "-Command", script], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=timeout, creationflags=NO_WINDOW)
    return r.stdout.strip()


_SVC_KEY = rf"SYSTEM\CurrentControlSet\Services\{SERVICE}"


def _service_cmdline() -> str | None:
    """Командная строка службы из реестра (WMI не отдаёт строки длиннее нескольких тысяч символов)."""
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, _SVC_KEY) as k:
            return str(winreg.QueryValueEx(k, "ImagePath")[0])
    except OSError:
        return None


def _service_running() -> bool:
    r = subprocess.run(["sc", "query", SERVICE], capture_output=True, text=True, creationflags=NO_WINDOW)
    return "RUNNING" in r.stdout


def detect() -> ZapretInfo | None:
    """Запущенный zapret: служба zapret или процесс winws/winws2."""
    import psutil
    cmd, service = None, False
    if _service_running():
        cmd, service = _service_cmdline(), True
    if not cmd:
        for p in psutil.process_iter(["name", "cmdline"]):
            if (p.info["name"] or "").lower() in ("winws.exe", "winws2.exe") and p.info["cmdline"]:
                cmd = subprocess.list2cmdline(p.info["cmdline"])
                break
    if not cmd:
        return None
    try:
        info = parse_cmdline(cmd)
    except Exception:
        log.exception("разбор командной строки zapret")
        return None
    info.service = service
    return info

def physical_ifindex(name: str) -> int | None:
    try:
        out = _ps(f"(Get-NetAdapter -Name '{name}' -ErrorAction SilentlyContinue).ifIndex")
        return int(out) if out else None
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None


def set_service_cmdline(cmd: str) -> None:
    """Меняет командную строку службы zapret (через реестр — без ограничений длины) и перезапускает её."""
    import winreg
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, _SVC_KEY, 0, winreg.KEY_QUERY_VALUE | winreg.KEY_SET_VALUE) as k:
        _, typ = winreg.QueryValueEx(k, "ImagePath")
        winreg.SetValueEx(k, "ImagePath", 0, typ, cmd)
    subprocess.run(["sc", "stop", SERVICE], capture_output=True, creationflags=NO_WINDOW)
    for _ in range(40):                      # ждём остановки, затем запускаем
        q = subprocess.run(["sc", "query", SERVICE], capture_output=True, text=True, creationflags=NO_WINDOW).stdout
        if "STOPPED" in q:
            break
        time.sleep(0.25)
    r = subprocess.run(["sc", "start", SERVICE], capture_output=True, text=True, creationflags=NO_WINDOW)
    if r.returncode != 0 and "1056" not in r.stdout:   # 1056 — уже запущена
        raise RuntimeError("zapret не запустился: " + r.stdout.strip()[-200:])