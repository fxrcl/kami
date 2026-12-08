"""Правила по сайтам: «через VPN» и «блокировать, пока VPN включён»."""
import re
import urllib.parse

_HOST_RE = re.compile(r"^(?=.{1,253}$)([a-z0-9-]{1,63}\.)+[a-z0-9-]{2,63}$")


def site_host(text: str) -> str:
    """Домен из того, что вставили в строку: ссылка, адрес или просто домен. «www.» отбрасывается."""
    s = (text or "").strip().lower()
    if not s:
        raise ValueError("вставьте ссылку на сайт")
    if "://" not in s:
        s = "http://" + s
    host = (urllib.parse.urlsplit(s).hostname or "").strip(".")
    if host.startswith("www."):
        host = host[4:]
    if not _HOST_RE.match(host):
        raise ValueError(f"не похоже на адрес сайта: {text.strip()}")
    return host


def site_domains(host: str, category: str | None) -> list[str]:
    """Домены правила Xray: группа geosite (всё, что сайт подгружает) + сам домен с поддоменами."""
    return ([f"geosite:{category}"] if category else []) + [f"domain:{host}"]
