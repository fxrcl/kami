"""Группы доменов из geosite.dat (база Xray): youtube.com -> geosite:youtube (ytimg.com, googlevideo.com, …).

Формат — protobuf: GeoSiteList{1: GeoSite}, GeoSite{1: code, 2: Domain}, Domain{1: type, 2: value}.
"""
import json
import threading

from .. import paths

_DOMAIN, _FULL = 2, 3          # типы доменов, по которым ищем (regex/plain-подстроки пропускаем)
_lock = threading.Lock()
_index: dict | None = None     # {"cats": {code: [домены]}, "by_domain": {домен: [code]}}


def _varint(b: bytes, i: int) -> tuple[int, int]:
    shift = res = 0
    while True:
        c = b[i]
        i += 1
        res |= (c & 0x7F) << shift
        if c < 0x80:
            return res, i
        shift += 7


def _fields(b: bytes, start: int = 0, end: int | None = None):
    """(номер поля, значение|срез) для length-delimited и varint полей."""
    i, end = start, len(b) if end is None else end
    while i < end:
        key, i = _varint(b, i)
        num, wt = key >> 3, key & 7
        if wt == 0:
            v, i = _varint(b, i)
            yield num, v
        elif wt == 2:
            ln, i = _varint(b, i)
            yield num, (i, i + ln)
            i += ln
        elif wt == 5:
            i += 4
        elif wt == 1:
            i += 8
        else:
            raise ValueError("geosite.dat: неизвестный тип поля")


def parse(data: bytes) -> dict[str, list[str]]:
    cats: dict[str, list[str]] = {}
    for num, (s, e) in _fields(data):
        if num != 1:
            continue
        code, domains = "", []
        for n, v in _fields(data, s, e):
            if n == 1:
                code = data[v[0]:v[1]].decode("utf-8", "replace").lower()
            elif n == 2:
                typ, val = 0, ""
                for dn, dv in _fields(data, v[0], v[1]):
                    if dn == 1:
                        typ = dv
                    elif dn == 2:
                        val = data[dv[0]:dv[1]].decode("utf-8", "replace").lower()
                if typ in (_DOMAIN, _FULL) and val:
                    domains.append(val)
        if code:
            cats[code] = domains
    return cats


def _load() -> dict:
    global _index
    with _lock:
        if _index is not None:
            return _index
        src = paths.XRAY_DIR / "geosite.dat"
        cache = paths.DATA_DIR / "geosite-index.json"
        stamp = f"{src.stat().st_size}:{int(src.stat().st_mtime)}"
        try:
            c = json.loads(cache.read_text("utf-8"))
            if c.get("stamp") == stamp:
                _index = c
                return _index
        except (OSError, ValueError):
            pass
        cats = parse(src.read_bytes())
        by_domain: dict[str, list[str]] = {}
        for code, doms in cats.items():
            for d in doms:
                by_domain.setdefault(d, []).append(code)
        _index = {"stamp": stamp, "cats": cats, "by_domain": by_domain}
        try:
            cache.parent.mkdir(parents=True, exist_ok=True)
            cache.write_text(json.dumps(_index), "utf-8")
        except OSError:
            pass
        return _index


def category_for(host: str) -> tuple[str, list[str]] | None:
    """Самая узкая группа geosite, в которую входит host (или его родительский домен)."""
    idx = _load()
    parts = host.lower().strip(".").split(".")
    found: set[str] = set()
    for k in range(len(parts) - 1):
        found.update(idx["by_domain"].get(".".join(parts[k:]), []))
    # «служебные» сборные списки (category-*, geolocation-*, tld-*) слишком широкие
    found = {c for c in found if not c.startswith(("category-", "geolocation-", "tld-")) and "@" not in c}
    if not found:
        return None
    best = min(found, key=lambda c: (len(idx["cats"][c]), c))
    return best, idx["cats"][best]
