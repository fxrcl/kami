from django.urls import path, re_path
from django.views.static import serve

from kami import paths

from . import views

urlpatterns = [
    path("", views.index),
    path("api/state", views.state),
    path("api/subscription", views.subscription),
    path("api/refresh", views.refresh),
    path("api/assign", views.assign),
    path("api/game", views.game),
    path("api/sites", views.sites),
    path("api/zapret", views.zapret_bind),
    path("api/ping", views.ping),
    path("api/icon", views.icon),
    path("api/settings", views.app_settings),
    path("api/author", views.open_author),
    re_path(r"^static/(?P<path>.+)$", serve, {"document_root": str(paths.STATIC_DIR)}),
]
