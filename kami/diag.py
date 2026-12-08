"""Диагностика режима «весь ПК»: kami.exe --diag [часть названия сервера].

Пишет отчёт в %APPDATA%\\Kami\\diag\\. Сохранённые настройки не меняет, VPN в конце выключает.
"""
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

from . import paths
from .core import xray as X
from .core.engine import Engine

NO_WINDOW = subprocess.CREATE_NO_WINDOW
TESTS = [
    ("dns: системный резолвер", ["powershell", "-NoProfile", "-Command",
                                 "Resolve-DnsName example.com -Type A -DnsOnly | Select-Object -First 1 | Format-List Name,IPAddress | Out-String"]),
    ("ipv4 по IP (без DNS)", ["curl.exe", "-4", "-s", "-S", "-m", "15", "https://1.1.1.1/cdn-cgi/trace"]),
    ("ipv4 по имени", ["curl.exe", "-4", "-s", "-S", "-m", "15", "https://ipwho.is/?fields=ip,country"]),
    ("ipv6 по имени", ["curl.exe", "-6", "-s", "-S", "-m", "15", "https://ipwho.is/?fields=ip,country"]),
    ("http generate_204", ["curl.exe", "-s", "-S", "-m", "15", "-o", "NUL", "-w", "%{http_code} %{remote_ip}",
                           "http://www.gstatic.com/generate_204"]),
    ("powershell", ["powershell", "-NoProfile", "-Command",
                    "(Invoke-WebRequest -UseBasicParsing -TimeoutSec 15 'https://ipwho.is/?fields=ip,country').Content"]),
]
# режим --apps: VPN только для cmd.exe, а замеры идут от программ без правила (как Chrome)
_W = "%{http_version} ip=%{remote_ip} dns=%{time_namelookup} connect=%{time_connect} tls=%{time_appconnect} total=%{time_total}"
APP_TESTS = [
    ("ipv6-адреса и приоритет", ["powershell", "-NoProfile", "-Command",
        "Get-NetIPAddress -AddressFamily IPv6 | ? PrefixOrigin -ne WellKnown | Format-Table InterfaceAlias,IPAddress -AutoSize | Out-String -Width 200; netsh interface ipv6 show prefixpolicies"]),
    ("DNS A/AAAA google.com", ["powershell", "-NoProfile", "-Command",
        "Measure-Command { $r = Resolve-DnsName www.google.com -DnsOnly } | % { '{0:N0} ms' -f $_.TotalMilliseconds }; Resolve-DnsName www.google.com -DnsOnly | Format-Table Type,IPAddress -AutoSize | Out-String"]),
    ("UDP: DNS к 1.1.1.1", ["powershell", "-NoProfile", "-Command",
        "Measure-Command { Resolve-DnsName example.com -Server 1.1.1.1 -DnsOnly -QuickTimeout } | % { '{0:N0} ms' -f $_.TotalMilliseconds }"]),
] + [
    (f"{name} {fam or 'auto'}", ["curl.exe", *([fam] if fam else []), "-s", "-S", "-m", "20", "-o", "NUL", "-w", _W, url])
    for name, url in [("google", "https://www.google.com/"), ("youtube", "https://www.youtube.com/"),
                      ("github", "https://github.com/"), ("ya.ru", "https://ya.ru/")]
    for fam in (None, "-4", "-6")
]

SYSTEM = [
    ("адаптеры", ["powershell", "-NoProfile", "-Command",
                  "Get-NetAdapter | Format-Table Name,InterfaceDescription,Status,ifIndex -AutoSize | Out-String -Width 200"]),
    ("маршруты по умолчанию", ["powershell", "-NoProfile", "-Command",
                               "Get-NetRoute | ? { $_.DestinationPrefix -in '0.0.0.0/0','0.0.0.0/1','128.0.0.0/1','::/0','::/1','8000::/1' } | Format-Table DestinationPrefix,ifIndex,NextHop,RouteMetric -AutoSize | Out-String -Width 200"]),
    ("DNS-серверы", ["powershell", "-NoProfile", "-Command",
                     "Get-DnsClientServerAddress | ? ServerAddresses | Format-Table InterfaceAlias,AddressFamily,ServerAddresses -AutoSize | Out-String -Width 200"]),
    ("процессы xray", ["powershell", "-NoProfile", "-Command",
                       "Get-Process xray,sing-box,Happ -ErrorAction SilentlyContinue | Format-Table Id,Name,Path -AutoSize | Out-String -Width 200"]),
]


def _run(cmd, timeout=25) -> str:
    t0 = time.time()
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="cp866" if cmd[0] == "nslookup" else "utf-8",
                           errors="replace", timeout=timeout, creationflags=NO_WINDOW)
        out = (r.stdout + ("\n[stderr] " + r.stderr if r.stderr.strip() else "")).strip()
        return f"[{time.time() - t0:.1f}s, код {r.returncode}] {out}"
    except subprocess.TimeoutExpired:
        return f"[{time.time() - t0:.1f}s] ТАЙМАУТ"
    except OSError as e:
        return f"[ошибка запуска] {e}"


def main(argv: list[str]) -> None:
    out_dir = paths.DATA_DIR / "diag"
    shutil.rmtree(out_dir, ignore_errors=True)
    out_dir.mkdir(parents=True)
    report = []

    def section(title, body=""):
        report.append(f"\n===== {title} =====\n{body}")
        (out_dir / "report.txt").write_text("\n".join(report), "utf-8")

    # подробный журнал фронта (TUN) и бэкендов
    orig_tun, orig_cfg = X.build_tun_config, X.build_config

    def tun_cfg(*a, **k):
        c = orig_tun(*a, **k)
        c["log"] = {"loglevel": "debug", "access": str(out_dir / "tun-access.log"), "error": str(out_dir / "tun-error.log")}
        return c

    def backend_cfg(*a, **k):
        c = orig_cfg(*a, **k)
        c["log"] = {"loglevel": "info", "access": str(out_dir / "backend-access.log"),
                    "error": str(out_dir / "backend-error.log")}
        return c

    X.build_tun_config, X.build_config = tun_cfg, backend_cfg

    apps_mode = "--apps" in argv
    argv = [a for a in argv if a != "--apps"]
    e = Engine()
    e.store.save = lambda: None                 # настройки пользователя не трогаем
    e.store.rules = {}
    e.store.settings["global"] = None
    servers = list(e.store.servers().values())
    want = " ".join(argv).strip().lower()
    srv = next((s for s in servers if want and want in s.name.lower()), None) or \
        next((s for s in servers if s.country and s.country != "eu"), None) or (servers[0] if servers else None)
    if srv is None:
        section("ОШИБКА", "нет сохранённой подписки — добавьте её в Kami и запустите диагностику снова")
        return
    section("сервер", f"{srv.name} ({srv.country}) id={srv.id}; физический адаптер: {X.physical_interface()}; "
                      f"режим: {'только cmd.exe через VPN, замеры от программ без правила' if apps_mode else 'весь ПК'}")
    tests = APP_TESTS if apps_mode else TESTS
    label = "С VPN ДЛЯ CMD" if apps_mode else "ВЕСЬ ПК"
    for title, cmd in SYSTEM:
        section(f"система до: {title}", _run(cmd))
    for title, cmd in tests:
        section(f"НАПРЯМУЮ: {title}", _run(cmd))

    try:
        if apps_mode:
            e.store.rules = {"cmd.exe": srv.id}
        else:
            e.store.settings["global"] = srv.id
        e.apply()
        section("tun", f"запущен: {'tun' in e.xray.running()}; ошибка движка: {e.error or '-'}")
        time.sleep(4)
        for title, cmd in SYSTEM[:3]:
            section(f"система с vpn: {title}", _run(cmd))
        for title, cmd in tests:
            section(f"{label}: {title}", _run(cmd))
        cfg = paths.RUNTIME_DIR / "tun.json"
        if cfg.exists():
            shutil.copy(cfg, out_dir / "tun.json")
    finally:
        e.store.settings["global"] = None
        e.store.rules = {}
        e.shutdown()
        for f in paths.RUNTIME_DIR.glob("*.log"):
            shutil.copy(f, out_dir / f"runtime-{f.name}")
        section("готово", f"VPN выключен. Файлы: {out_dir}")


if __name__ == "__main__":
    main(sys.argv[1:])
