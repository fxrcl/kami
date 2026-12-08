import secrets

from kami import paths

DEBUG = False
SECRET_KEY = secrets.token_hex(32)
ALLOWED_HOSTS = ["127.0.0.1", "localhost"]
ROOT_URLCONF = "kami.web.urls"
INSTALLED_APPS = ["kami.web"]
MIDDLEWARE = ["django.middleware.common.CommonMiddleware"]
DATABASES = {}
USE_TZ = True
TEMPLATES = [{
    "BACKEND": "django.template.backends.django.DjangoTemplates",
    "DIRS": [str(paths.TEMPLATES_DIR)],
    "APP_DIRS": False,
}]
# Токен, без которого API не отвечает: защищает от запросов сторонних сайтов к localhost
API_TOKEN = secrets.token_urlsafe(24)
