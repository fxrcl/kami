"""Загрузка, разбор и хранение подписок."""
import base64
import hashlib
import json
import threading
import time
import urllib.parse
import urllib.request
from dataclasses import asdict, dataclass, field

from .. import paths
from .flags import country_code, strip_flags

USER_AGENT = "Happ/4.6.1"  # со старой версией провайдеры шлют заглушку «обновите приложение»


@dataclass
class Server:
    id: str
    name: str            # название без эмодзи-флага
    country: str | None  # ISO-код для SVG-флага
    config: dict         # полный конфиг Xray


@dataclass
class Subscription:
    url: str
    title: str = ""
    upload: int = 0
    download: int = 0
    total: int = 0
    expire: int = 0
    announce: str = ""
    update_hours: float = 2
    updated_at: float = 0
    error: str = ""
    servers: list[Server] = field(default_factory=list)


# ---------- разбор ----------

def _b64(s: str) -> bytes:
    s = s.strip().replace("-", "+").replace("_", "/")
    return base64.b64decode(s + "=" * (-len(s) % 4))


def _server_id(name: str, sub_url: str) -> str:
    return hashlib.sha1(f"{sub_url}|{name}".encode()).hexdigest()[:12]


def _make_server(raw_name: str, config: dict, index: int, sub_url: str) -> Server:
    return Server(
        id=_server_id(raw_name, sub_url),
        name=strip_flags(raw_name) or f"Сервер {index + 1}",
        country=country_code(raw_name),
        config=config,
    )


def _stream(q: dict, net: str, security: str) -> dict:
    g = lambda k, d="": q.get(k, [d])[0]
    s: dict = {"network": net or "tcp", "security": security or "none"}
    if security == "tls":
        s["tlsSettings"] = {"serverName": g("sni"), "fingerprint": g("fp", "chrome")}
        if g("alpn"):
            s["tlsSettings"]["alpn"] = g("alpn").split(",")
    elif security == "reality":
        s["realitySettings"] = {"serverName": g("sni"), "fingerprint": g("fp", "chrome"),
                                "publicKey": g("pbk"), "shortId": g("sid"), "spiderX": g("spx")}
    if net == "ws":
        s["wsSettings"] = {"path": g("path", "/"), "host": g("host")}
    elif net == "grpc":
        s["grpcSettings"] = {"serviceName": g("serviceName")}
    elif net in ("xhttp", "splithttp"):
        s["xhttpSettings"] = {"path": g("path", "/"), "host": g("host"), "mode": g("mode", "auto")}
    elif net == "httpupgrade":
        s["httpupgradeSettings"] = {"path": g("path", "/"), "host": g("host")}
    return s


def link_to_config(link: str) -> tuple[str, dict] | None:
    """vless:// trojan:// ss:// vmess:// -> (имя, конфиг Xray)."""
    link = link.strip()
    scheme = link.split("://", 1)[0].lower()
    try:
        if scheme == "vmess":
            j = json.loads(_b64(link[8:]))
            q = {k: [str(v)] for k, v in j.items()}
            q["sni"] = [j.get("sni") or j.get("host", "")]
            ob = {"protocol": "vmess", "settings": {"vnext": [{"address": j["add"], "port": int(j["port"]),
                  "users": [{"id": j["id"], "security": j.get("scy", "auto")}]}]},
                  "streamSettings": _stream(q, j.get("net", "tcp"), j.get("tls", ""))}
            name = j.get("ps", "")
        else:
            u = urllib.parse.urlsplit(link)
            q = urllib.parse.parse_qs(u.query)
            name = urllib.parse.unquote(u.fragment)
            user = urllib.parse.unquote(u.username or "")
            if scheme == "vless":
                ob = {"protocol": "vless", "settings": {"vnext": [{"address": u.hostname, "port": u.port,
                      "users": [{"id": user, "encryption": q.get("encryption", ["none"])[0],
                                 "flow": q.get("flow", [""])[0]}]}]},
                      "streamSettings": _stream(q, q.get("type", ["tcp"])[0], q.get("security", ["none"])[0])}
            elif scheme == "trojan":
                ob = {"protocol": "trojan", "settings": {"servers": [{"address": u.hostname, "port": u.port,
                      "password": user}]},
                      "streamSettings": _stream(q, q.get("type", ["tcp"])[0], q.get("security", ["tls"])[0])}
            elif scheme == "ss":
                if u.password is None:
                    method, pw = _b64(user).decode().split(":", 1)
                else:
                    method, pw = user, urllib.parse.unquote(u.password)
                ob = {"protocol": "shadowsocks", "settings": {"servers": [{"address": u.hostname,
                      "port": u.port, "method": method, "password": pw}]}}
            else:
                return None
    except Exception:
        return None
    ob["tag"] = "proxy"
    return name, {"outbounds": [ob, {"protocol": "freedom", "tag": "direct"}]}


def parse_subscription(body: bytes, sub_url: str = "") -> list[Server]:
    servers = _parse(body, sub_url)
    seen: dict[str, int] = {}
    for s in servers:  # одинаковые названия -> разные id
        n = seen.get(s.id, 0)
        seen[s.id] = n + 1
        if n:
            s.id = f"{s.id}-{n}"
    return servers


def _parse(body: bytes, sub_url: str) -> list[Server]:
    text = body.decode("utf-8", "replace").strip().lstrip("﻿")
    if text[:1] in "[{":
        data = json.loads(text)
        items = data if isinstance(data, list) else [data]
        return [_make_server(it.get("remarks", ""), it, i, sub_url)
                for i, it in enumerate(items) if isinstance(it, dict) and it.get("outbounds")]
    if "://" not in text:
        try:
            text = _b64(text).decode("utf-8", "replace")
        except Exception:
            return []
    servers = []
    for line in text.splitlines():
        parsed = link_to_config(line)
        if parsed:
            servers.append(_make_server(parsed[0], parsed[1], len(servers), sub_url))
    return servers


def _header_text(v: str | None) -> str:
    if not v:
        return ""
    if v.startswith("base64:"):
        try:
            return _b64(v[7:]).decode("utf-8", "replace")
        except Exception:
            return ""
    return v


def apply_headers(sub: Subscription, headers: dict) -> None:
    h = {k.lower(): v for k, v in headers.items()}
    sub.title = _header_text(h.get("profile-title")) or sub.title or urllib.parse.urlsplit(sub.url).hostname or ""
    sub.announce = _header_text(h.get("announce"))
    info = h.get("subscription-userinfo", "")
    for part in info.split(";"):
        if "=" in part:
            k, v = part.split("=", 1)
            if k.strip() in ("upload", "download", "total", "expire"):
                try:
                    setattr(sub, k.strip(), int(float(v)))
                except ValueError:
                    pass
    try:
        sub.update_hours = max(0.25, float(h.get("profile-update-interval", sub.update_hours)))
    except ValueError:
        pass


def fetch(url: str, timeout: float = 20) -> tuple[bytes, dict]:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "*/*"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read(), dict(r.headers.items())


def refresh(sub: Subscription) -> None:
    """Обновляет подписку; при ошибке оставляет старые серверы и пишет error."""
    try:
        body, headers = fetch(sub.url)
        servers = parse_subscription(body, sub.url)
        if not servers:
            raise ValueError("в подписке нет серверов")
        apply_headers(sub, headers)
        sub.servers = servers
        sub.error = ""
        sub.updated_at = time.time()
    except Exception as e:  # сеть, формат
        sub.error = str(e)


# ---------- хранение ----------

class Store:
    """Подписки на диске: %APPDATA%\\Kami\\data.json."""

    def __init__(self, path=paths.DATA_FILE):
        self.path = path
        self.lock = threading.RLock()
        self.subscriptions: list[Subscription] = []
        self.rules: dict[str, str] = {}  # имя exe -> server_id
        self.settings: dict = {"intro": True}
        # сайты: {"host", "mode": "vpn"|"block", "server", "category", "count", "sample"}
        self.sites: list[dict] = []

    def load(self) -> None:
        try:
            data = json.loads(self.path.read_text("utf-8"))
        except (OSError, ValueError):
            return
        subs = []
        for s in data.get("subscriptions", []):
            servers = [Server(**sv) for sv in s.pop("servers", [])]
            subs.append(Subscription(**s, servers=servers))
        with self.lock:
            self.subscriptions = subs
            self.rules = dict(data.get("rules", {}))
            self.settings.update(data.get("settings", {}))
            self.sites = list(data.get("sites", []))

    def save(self) -> None:
        with self.lock:
            data = {"subscriptions": [asdict(s) for s in self.subscriptions], "rules": dict(self.rules),
                    "settings": dict(self.settings), "sites": [dict(s) for s in self.sites]}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False), "utf-8")
        tmp.replace(self.path)

    def servers(self) -> dict[str, Server]:
        with self.lock:
            return {sv.id: sv for s in self.subscriptions for sv in s.servers}
