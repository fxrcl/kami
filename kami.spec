# PyInstaller: один kami.exe с запросом прав администратора
import os

from PyInstaller.utils.hooks import collect_submodules

# имя exe: KAMI_EXE_NAME=kami-v1.1 — чтобы собрать рядом с запущенным kami.exe, не трогая его
EXE_NAME = os.environ.get("KAMI_EXE_NAME", "kami")

hidden = (
    collect_submodules("kami")
    + collect_submodules("django.template")
    + collect_submodules("django.templatetags")
    + ["django.middleware.common", "django.views.static", "waitress", "pystray._win32"]
)

a = Analysis(
    ["kami_main.py"],
    pathex=["."],
    datas=[
        ("vendor/xray/xray.exe", "vendor/xray"),
        ("vendor/xray/wintun.dll", "vendor/xray"),
        ("vendor/xray/geoip.dat", "vendor/xray"),
        ("vendor/xray/geosite.dat", "vendor/xray"),
        ("kami/static", "kami/static"),
        ("kami/web/templates", "kami/web/templates"),
    ],
    hiddenimports=hidden,
    excludes=["tkinter", "pytest", "pydivert", "numpy", "cv2"],
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, a.binaries, a.datas, [],
    name=EXE_NAME,
    icon="build/kami.ico",
    console=False,
    uac_admin=True,
    upx=False,
)
