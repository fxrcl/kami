import json
import os
import threading
from functools import wraps

from django.conf import settings
from django.http import HttpResponse, JsonResponse
from django.shortcuts import render

from kami.core import processes

ENGINE = None  # задаётся в kami.app


def api(fn):
    @wraps(fn)
    def wrapper(request, *a, **kw):
        token = request.headers.get("X-Kami-Token") or request.GET.get("t")
        if token != settings.API_TOKEN:
            return JsonResponse({"error": "forbidden"}, status=403)
        try:
            body = json.loads(request.body or b"{}") if request.method == "POST" else {}
            return fn(request, body, *a, **kw)
        except ValueError as e:
            return JsonResponse({"error": str(e)}, status=400)
    return wrapper


def index(request):
    intro = ENGINE.store.settings.get("intro", True) if ENGINE else False
    return render(request, "index.html", {"token": settings.API_TOKEN, "intro": intro})


@api
def app_settings(request, body):
    if "global" in body:  # перезапуск TUN занимает секунду-две — не держим запрос
        threading.Thread(target=ENGINE.set_settings, args=(body,), daemon=True).start()
    else:
        ENGINE.set_settings(body)
    return JsonResponse({"ok": True})


AUTHOR_URL = "https://t.me/fxrcl"


@api
def open_author(request, body):
    os.startfile(AUTHOR_URL)  # только этот адрес — произвольные ссылки не открываем
    return JsonResponse({"ok": True})


@api
def state(request, body):
    return JsonResponse(ENGINE.state(request.GET.get("all") == "1"))


@api
def subscription(request, body):
    url = (body.get("url") or "").strip()
    if body.get("remove"):
        ENGINE.remove_subscription(url)
    else:
        ENGINE.add_subscription(url)
    return JsonResponse({"ok": True})


@api
def refresh(request, body):
    threading.Thread(target=ENGINE.refresh, daemon=True).start()
    return JsonResponse({"ok": True})


@api
def ping(request, body):
    threading.Thread(target=ENGINE.ping, daemon=True).start()
    return JsonResponse({"ok": True})


@api
def sites(request, body):
    """{url, mode, server} — добавить; {host, remove: true} — удалить; {host, server} — сменить сервер."""
    if body.get("remove"):
        ENGINE.remove_site(body.get("host") or "")
        return JsonResponse({"ok": True})
    if body.get("host") and body.get("server"):
        ENGINE.set_site_server(body["host"], body["server"])
        return JsonResponse({"ok": True})
    site = ENGINE.add_site(body.get("url") or "", body.get("mode") or "vpn", body.get("server"))
    return JsonResponse({"ok": True, "site": site})


@api
def zapret_bind(request, body):
    """{bind: true} — держать zapret на сетевой карте; {bind: false} — вернуть исходные параметры службы."""
    ENGINE.zapret_bind(bool(body.get("bind")))
    return JsonResponse({"ok": True})


@api
def game(request, body):
    """{key: "ip:port"} — заново замерить пути до игрового сервера."""
    key = body.get("key") or ""
    if key not in ENGINE.game.dests:
        raise ValueError("сервер не найден")
    threading.Thread(target=ENGINE.game.remeasure, args=(key,), daemon=True).start()
    return JsonResponse({"ok": True})


@api
def assign(request, body):
    name = body.get("name") or ""
    if not name:
        raise ValueError("не указана программа")
    threading.Thread(target=ENGINE.assign, args=(name, body.get("server")), daemon=True).start()
    return JsonResponse({"ok": True})


@api
def icon(request, body):
    data = processes.icon_png(request.GET.get("exe", ""))
    if not data:
        return HttpResponse(status=404)
    resp = HttpResponse(data, content_type="image/png")
    resp["Cache-Control"] = "max-age=86400"
    return resp
