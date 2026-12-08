"""Определение страны сервера по названию: эмодзи-флаг или словарь городов/стран."""
import re

# Пары regional indicator (🇩🇪 = U+1F1E9 U+1F1EA)
_FLAG_RE = re.compile("([\U0001F1E6-\U0001F1FF])([\U0001F1E6-\U0001F1FF])")

_NAMES = {
    "at": ["вена", "австри", "vienna", "austria"],
    "de": ["франкфурт", "берлин", "мюнхен", "герман", "frankfurt", "berlin", "germany"],
    "nl": ["амстердам", "нидерланд", "голланд", "amsterdam", "netherlands"],
    "pl": ["варшав", "польш", "warsaw", "poland"],
    "us": ["нью-йорк", "нью йорк", "сша", "америк", "new york", "usa", "united states", "лос-анджелес", "майами"],
    "ru": ["москв", "россия", "питер", "санкт-петербург", "moscow", "russia"],
    "au": ["сидней", "австрали", "sydney", "australia"],
    "lt": ["вильнюс", "литв", "vilnius", "lithuania"],
    "lv": ["рига", "латви", "riga", "latvia"],
    "ee": ["таллин", "эстони", "tallinn", "estonia"],
    "fi": ["хельсинки", "финлянд", "helsinki", "finland"],
    "se": ["стокгольм", "швеци", "stockholm", "sweden"],
    "gb": ["лондон", "британ", "англи", "london", "united kingdom"],
    "fr": ["париж", "франци", "paris", "france"],
    "tr": ["стамбул", "турци", "istanbul", "turkey"],
    "kz": ["алматы", "астана", "казахстан", "kazakhstan"],
    "jp": ["токио", "япони", "tokyo", "japan"],
    "sg": ["сингапур", "singapore"],
    "hk": ["гонконг", "hong kong"],
    "ch": ["цюрих", "швейцари", "zurich", "switzerland"],
    "cz": ["прага", "чехи", "prague", "czech"],
    "es": ["мадрид", "испани", "madrid", "spain"],
    "it": ["милан", "рим", "итали", "milan", "italy"],
    "ca": ["торонто", "канад", "toronto", "canada"],
    "ae": ["дубай", "оаэ", "dubai", "emirates"],
    "eu": ["европ", "europe"],
}


def country_code(name: str) -> str | None:
    """ISO-код страны (нижний регистр) или None."""
    m = _FLAG_RE.search(name or "")
    if m:
        return "".join(chr(ord(c) - 0x1F1E6 + ord("a")) for c in m.groups())
    low = (name or "").lower()
    for code, words in _NAMES.items():
        if any(w in low for w in words):
            return code
    return None


def strip_flags(name: str) -> str:
    """Название без эмодзи-флагов (их заменяет SVG)."""
    return re.sub(r"\s{2,}", " ", _FLAG_RE.sub("", name or "")).strip()
