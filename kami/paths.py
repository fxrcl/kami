"""Пути к ресурсам (работают и из исходников, и из exe PyInstaller) и к данным пользователя."""
import os
import sys
from pathlib import Path

BASE = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))

XRAY_DIR = BASE / "vendor" / "xray"
XRAY_EXE = XRAY_DIR / "xray.exe"
WINDIVERT_DLL = BASE / "vendor" / "windivert" / "WinDivert.dll"
STATIC_DIR = BASE / "kami" / "static"
TEMPLATES_DIR = BASE / "kami" / "web" / "templates"

DATA_DIR = Path(os.environ.get("APPDATA", Path.home())) / "Kami"
DATA_FILE = DATA_DIR / "data.json"
RUNTIME_DIR = DATA_DIR / "runtime"
LOG_FILE = DATA_DIR / "kami.log"
