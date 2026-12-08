"""Состояние приложения: подписки, правила «программа -> сервер», процессы xray (TUN + серверы)."""
import logging
import threading

import psutil
import time

from . import geosite, processes, zapret
from .gameroute import GAME_KEY, GameRouter
from .sites import site_domains, site_host
from .ping import ping_servers
from .subscription import Store, Subscription, refresh
from .xray import TUN_KEY, XrayManager, physical_interface

log = logging.getLogger("kami.engine")
AUTO = "@auto"   # правило программы «лучший путь» (игровой маршрутизатор)
NO_INHERIT = {"conhost.exe", "openconsole.exe", "xray.exe", "kami.exe"}


def compute_inherited(rules: dict[str, str], procs) -> dict[str, str]:
    """Имена программ, запущенных из назначенных (консоль -> claude.exe -> node.exe), -> сервер родителя.

    procs: [(pid, ppid, name)]. Своё правило важнее унаследованного; ближайший назначенный предок главнее.
    """
    if not rules:
        return {}
    parent = {pid: ppid for pid, ppid, _ in procs}
    name = {pid: n for pid, _, n in procs}
    out: dict[str, str] = {}
    for pid, _, n in procs:
        if n in rules or n.lower() in NO_INHERIT:
            continue
        p, seen = parent.get(pid), set()
        while p and p not in seen:
            seen.add(p)
            sid = rules.get(name.get(p, ""))
            if sid:
                out.setdefault(n, sid)
                break
            p = parent.get(p)
    return out


class Engine:
    def __init__(self):
        self.store = Store()
        self.store.load()                 # сохранённые подписки и правила — сразу при запуске
        self.xray = XrayManager()
        self.error = ""
        self.busy: set[str] = set()       # url обновляемых подписок
        self._apply_lock = threading.Lock()
        self.pings: dict[str, int | None] = {}  # server_id -> мс (None — не отвечает)
        self.pinging = False
        self.inherited: dict[str, str] = {}      # имя exe -> сервер, унаследованный от консоли
        self.game = GameRouter(self.xray, self.store.servers)
        self.zapret: zapret.ZapretInfo | None = None
        self.zapret_ifindex: int | None = None   # физический адаптер, к которому привязываем zapret
        self._zapret_checked = 0.0

    # ---------- запуск/остановка ----------
    def start(self) -> None:
        try:
            self._check_zapret(force=True)       # правила zapret — сразу, до первого включения TUN
        except Exception:
            log.exception("zapret")
        threading.Thread(target=self._background, daemon=True, name="engine").start()
        threading.Thread(target=self.apply, daemon=True).start()

    def shutdown(self) -> None:
        self.xray.stop_all()

    # ---------- подписки ----------
    def add_subscription(self, url: str) -> None:
        url = url.strip()
        if not url.lower().startswith(("http://", "https://")):
            raise ValueError("нужна ссылка http(s)://")
        with self.store.lock:
            if any(s.url == url for s in self.store.subscriptions):
                return
            sub = Subscription(url=url)
            self.store.subscriptions.append(sub)
        self.refresh(sub)

    def remove_subscription(self, url: str) -> None:
        with self.store.lock:
            self.store.subscriptions = [s for s in self.store.subscriptions if s.url != url]
        self.store.save()
        self.apply()

    def refresh(self, sub: Subscription | None = None) -> None:
        for s in [sub] if sub else list(self.store.subscriptions):
            self.busy.add(s.url)
            try:
                refresh(s)
            finally:
                self.busy.discard(s.url)
        self.store.save()
        self.apply()

    # ---------- правила ----------
    def assign(self, name: str, server_id: str | None) -> None:
        with self.store.lock:
            if server_id:
                self.store.rules[name] = server_id
            else:
                self.store.rules.pop(name, None)
        self.store.save()
        self._update_inherited()   # уже запущенные из этой консоли программы — сразу
        self.apply()

    # ---------- сайты ----------
    def add_site(self, text: str, mode: str, server_id: str | None = None) -> dict:
        """Сайт из строки url: mode «vpn» (через сервер) или «block» (блокировать, пока VPN включён)."""
        if mode not in ("vpn", "block"):
            raise ValueError("неизвестный режим")
        host = site_host(text)
        if mode == "vpn" and server_id not in self.store.servers():
            raise ValueError("выберите сервер")
        try:
            found = geosite.category_for(host)
        except Exception:                      # нет geosite.dat — правило только по самому домену
            log.exception("geosite")
            found = None
        site = {"host": host, "mode": mode, "server": server_id if mode == "vpn" else None,
                "category": found[0] if found else None, "count": len(found[1]) if found else 0,
                "sample": sorted((d for d in (found[1] if found else []) if d != host), key=lambda d: (len(d), d))[:6]}
        with self.store.lock:
            self.store.sites = [s for s in self.store.sites if s["host"] != host] + [site]
        self.store.save()
        self.apply()
        return site

    def remove_site(self, host: str) -> None:
        with self.store.lock:
            self.store.sites = [s for s in self.store.sites if s["host"] != host]
        self.store.save()
        self.apply()

    def set_site_server(self, host: str, server_id: str) -> None:
        if server_id not in self.store.servers():
            raise ValueError("сервер не найден")
        with self.store.lock:
            for s in self.store.sites:
                if s["host"] == host:
                    s.update(mode="vpn", server=server_id)
        self.store.save()
        self.apply()

    def apply(self) -> None:
        """Приводит процессы xray в соответствие с правилами."""
        with self._apply_lock:
            servers = self.store.servers()
            with self.store.lock:
                rules = dict(self.store.rules)
                glob = self.store.settings.get("global")
                sites = [dict(s) for s in self.store.sites]
            wanted: dict[str, list[str]] = {}
            if glob in servers:
                wanted[glob] = []
            for name, sid in {**self.inherited, **rules}.items():
                if sid in servers:
                    wanted.setdefault(sid, []).append(name)
            for s in sites:                      # сайты «через VPN» тоже требуют свой сервер
                if s["mode"] == "vpn" and s["server"] in servers:
                    wanted.setdefault(s["server"], [])
            site_rules = [(site_domains(s["host"], s.get("category")), s["server"] if s["mode"] == "vpn" else None)
                          for s in sites if s["mode"] == "block" or s["server"] in servers]
            routes, errors = {}, []
            for sid, names in wanted.items():
                try:
                    routes[sid] = (self.xray.ensure(servers[sid]), names)
                except Exception as e:
                    errors.append(f"{servers[sid].name}: {e}")
            auto = sorted(n for n, v in {**self.inherited, **rules}.items() if v == AUTO)
            keep = set(routes)
            if auto:                             # игры с «лучшим путём» — через игровой маршрутизатор
                try:
                    routes[GAME_KEY] = (self.game.ensure(), auto)
                    keep |= {GAME_KEY} | self.game.needed_servers()
                except Exception as e:
                    errors.append(f"игровой маршрутизатор: {e}")
            self.xray.sync(keep)
            try:
                self.xray.apply_tun(routes, glob if glob in routes else None, site_rules, self._zapret_rules())
            except Exception as e:
                errors.append(str(e))
            self.error = "; ".join(errors)
            if errors:
                log.error(self.error)

    def ping(self) -> None:
        """Проверка задержки всех серверов; результаты появляются в state по мере готовности."""
        if self.pinging:
            return
        self.pinging = True
        servers = list(self.store.servers().values())
        for s in servers:
            self.pings.pop(s.id, None)
        try:
            ping_servers(servers, on_result=lambda sid, ms: self.pings.__setitem__(sid, ms))
        except Exception as e:
            log.exception("ping")
            self.error = f"проверка пинга: {e}"
        finally:
            self.pinging = False

    def set_settings(self, values: dict) -> None:
        with self.store.lock:
            if "intro" in values:
                self.store.settings["intro"] = bool(values["intro"])
            if "inherit" in values:
                self.store.settings["inherit"] = bool(values["inherit"])
            if "zapret_direct" in values:
                self.store.settings["zapret_direct"] = bool(values["zapret_direct"])
            if "global" in values:  # сервер для всего ПК или None
                self.store.settings["global"] = values["global"] or None
        self.store.save()
        if "global" in values or "inherit" in values or "zapret_direct" in values:
            self._update_inherited()
            self.apply()

    # ---------- фон ----------
    def _background(self) -> None:
        threading.Thread(target=self.refresh, daemon=True).start()  # свежая подписка после старта
        while True:
            time.sleep(2)
            try:
                # новые/закрытые программы из консолей с VPN — правила меняются на лету
                changed = self._update_inherited()
                changed = self._check_zapret() or changed
                if changed:
                    self.apply()
                # упавший xray — перезапустить
                with self.store.lock:
                    used = ({sid for sid in self.store.rules.values()} | ({self.store.settings.get("global")} - {None})
                            | {s["server"] for s in self.store.sites if s["mode"] == "vpn"})
                running = self.xray.running()
                servers = self.store.servers()
                need = {sid for sid in used if sid in servers}
                if AUTO in used:
                    need |= {GAME_KEY}
                if need and (TUN_KEY not in running or not need <= running):
                    self.apply()
                if GAME_KEY in running:
                    self.game.poll()             # новые игровые серверы -> замер пути
                now = time.time()
                for s in list(self.store.subscriptions):
                    if s.url not in self.busy and now - s.updated_at > s.update_hours * 3600:
                        s.updated_at = now - s.update_hours * 3600 + 600  # при ошибке — повтор через 10 мин
                        threading.Thread(target=self.refresh, args=(s,), daemon=True).start()
            except Exception:
                log.exception("фон")

    # ---------- zapret ----------
    def _zapret_rules(self) -> dict | None:
        z = self.zapret
        if not z or not self.store.settings.get("zapret_direct", True):
            return None
        return {"domains": z.domains, "ips": z.ips, "udp_ports": z.udp_ports}

    def _check_zapret(self, force: bool = False) -> bool:
        """Обновляет сведения о zapret; при согласии держит его на сетевой карте. True — если правила изменились."""
        now = time.time()
        if not force and now - self._zapret_checked < 10:
            return False
        self._zapret_checked = now
        old = self._zapret_rules()
        self.zapret = zapret.detect()
        if self.zapret and self.zapret.service and self.store.settings.get("zapret_iface"):
            if self.zapret_ifindex is None or force:
                self.zapret_ifindex = zapret.physical_ifindex(physical_interface())
            if self.zapret_ifindex and self.zapret.iface != self.zapret_ifindex:
                try:
                    zapret.set_service_cmdline(zapret.with_iface(self.zapret.cmdline, self.zapret_ifindex))
                    log.info("zapret привязан к интерфейсу %s", self.zapret_ifindex)
                    self.zapret = zapret.detect()
                except Exception as e:
                    self.error = f"zapret: {e}"
                    log.exception("zapret iface")
        return self._zapret_rules() != old

    def zapret_bind(self, on: bool) -> None:
        """Кнопка «держать zapret на сетевой карте» / «вернуть как было»."""
        z = zapret.detect()
        if not z or not z.service:
            raise ValueError("служба zapret не найдена — привязка возможна только для zapret, установленного как служба")
        with self.store.lock:
            if on:
                if not self.store.settings.get("zapret_backup"):
                    self.store.settings["zapret_backup"] = z.cmdline     # исходная строка — чтобы вернуть
                self.store.settings["zapret_iface"] = True
            else:
                self.store.settings["zapret_iface"] = False
        self.store.save()
        if on:
            self._check_zapret(force=True)
        else:
            backup = self.store.settings.get("zapret_backup")
            zapret.set_service_cmdline(backup if backup else zapret.without_iface(z.cmdline))
            with self.store.lock:
                self.store.settings.pop("zapret_backup", None)
            self.store.save()
            self.zapret = zapret.detect()

    def _update_inherited(self) -> bool:
        """Пересчитывает программы, унаследовавшие сервер от консоли. True — если набор изменился."""
        with self.store.lock:
            rules = dict(self.store.rules)
            on = self.store.settings.get("inherit", True)
        new: dict[str, str] = {}
        if on and rules:
            procs = [(p.info["pid"], p.info["ppid"], p.info["name"] or "")
                     for p in psutil.process_iter(["pid", "ppid", "name"])]
            new = compute_inherited(rules, procs)
        if new != self.inherited:
            log.info("наследуют VPN от консоли: %s", new)
            self.inherited = new
            return True
        return False

    def _zapret_state(self) -> dict | None:
        z = self.zapret
        if not z:
            return None
        return {"service": z.service, "iface": z.iface, "domains": len(z.domains), "ips": len(z.ips),
                "bound": bool(self.store.settings.get("zapret_iface")), "backup": bool(self.store.settings.get("zapret_backup")),
                "version": "2" if z.exe.lower().endswith("winws2.exe") else "1"}

    # ---------- для UI ----------
    def state(self, show_all: bool = False) -> dict:
        with self.store.lock:
            subs = [{
                "url": s.url, "title": s.title, "used": s.upload + s.download, "total": s.total,
                "expire": s.expire, "announce": s.announce, "updated": s.updated_at, "error": s.error,
                "loading": s.url in self.busy,
                "servers": [{"id": v.id, "name": v.name, "country": v.country} for v in s.servers],
            } for s in self.store.subscriptions]
            rules = dict(self.store.rules)
        inherited = dict(self.inherited)
        apps = processes.list_apps(show_all, keep=set(rules) | set(inherited))
        seen = {a["name"] for a in apps}
        for name in rules:          # правила для незапущенных программ тоже видны
            if name not in seen:
                apps.append({"name": name, "exe": "", "titles": [], "count": 0})
        for a in apps:
            a["server"] = rules.get(a["name"])
            a["inherited"] = None if a["server"] else inherited.get(a["name"])
        running = self.xray.running()
        return {"subscriptions": subs, "apps": apps, "active": TUN_KEY in running,
                "settings": {k: v for k, v in self.store.settings.items() if k != "zapret_backup"},
                "sites": [dict(s) for s in self.store.sites], "zapret": self._zapret_state(),
                "game": self.game.state(),
                "pings": dict(self.pings), "pinging": self.pinging,
                "running": sorted(running - {TUN_KEY}), "error": self.error}
