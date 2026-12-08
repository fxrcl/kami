"""Список открытых программ (окна + консоли) и иконки exe."""
import ctypes
import io
import os
import threading
from ctypes import wintypes

import psutil

user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32")
shell32 = ctypes.WinDLL("shell32")

SHELLS = {"cmd.exe", "powershell.exe", "pwsh.exe", "wsl.exe", "bash.exe", "ssh.exe", "python.exe",
          "node.exe", "git-bash.exe", "nu.exe"}
HIDDEN = {"explorer.exe", "textinputhost.exe", "applicationframehost.exe", "systemsettings.exe",
          "shellexperiencehost.exe", "searchhost.exe", "startmenuexperiencehost.exe", "lockapp.exe",
          "conhost.exe", "openconsole.exe", "msedgewebview2.exe"}
SELF_PID = os.getpid()

gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
gdi32.CreateCompatibleDC.restype = wintypes.HDC
gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
gdi32.SelectObject.restype = wintypes.HGDIOBJ
gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
gdi32.DeleteDC.argtypes = [wintypes.HDC]
user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.IsWindowVisible.argtypes = [wintypes.HWND]
user32.GetWindow.argtypes = [wintypes.HWND, ctypes.c_uint]
user32.GetWindow.restype = wintypes.HWND
user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]


def window_titles() -> dict[int, str]:
    """PID -> заголовок главного видимого окна."""
    res: dict[int, str] = {}

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def cb(hwnd, _):
        if not user32.IsWindowVisible(hwnd) or user32.GetWindow(hwnd, 4):  # GW_OWNER
            return True
        if user32.GetWindowLongW(hwnd, -20) & 0x80:                       # WS_EX_TOOLWINDOW
            return True
        n = user32.GetWindowTextLengthW(hwnd)
        if not n:
            return True
        buf = ctypes.create_unicode_buffer(n + 1)
        user32.GetWindowTextW(hwnd, buf, n + 1)
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if len(buf.value) > len(res.get(pid.value, "")):
            res[pid.value] = buf.value
        return True

    user32.EnumWindows(cb, 0)
    return res


def list_apps(show_all: bool = False, keep: set[str] | None = None) -> list[dict]:
    """Программы, сгруппированные по имени exe (правило TUN тоже работает по имени).

    По умолчанию — только те, у кого есть окно, плюс консоли и всё, для чего уже есть правило.
    """
    keep = keep or set()
    titles = window_titles()
    apps: dict[str, dict] = {}
    for p in psutil.process_iter(["pid", "name", "exe"]):
        info = p.info
        pid, name = info["pid"], info["name"] or ""
        if pid in (0, 4, SELF_PID) or not name or name.lower() == "xray.exe":
            continue
        low = name.lower()
        title = titles.get(pid, "")
        if not show_all and name not in keep and (low in HIDDEN or not (title or low in SHELLS)):
            continue
        a = apps.setdefault(name, {"name": name, "exe": info["exe"] or "", "titles": [], "count": 0})
        a["count"] += 1
        if not a["exe"] and info["exe"]:
            a["exe"] = info["exe"]
        if title and title not in a["titles"]:
            a["titles"].append(title)
    out = list(apps.values())
    out.sort(key=lambda a: (not a["titles"], a["name"].lower()))
    return out


# ---------- иконки ----------

class _BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
                ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG),
                ("biYPelsPerMeter", wintypes.LONG), ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD)]


_icon_cache: dict[str, bytes | None] = {}
_icon_lock = threading.Lock()


def icon_png(exe: str, size: int = 32) -> bytes | None:
    with _icon_lock:
        if exe in _icon_cache:
            return _icon_cache[exe]
        data = None
        try:
            data = _extract(exe, size)
        except Exception:
            pass
        _icon_cache[exe] = data
        return data


def _extract(exe: str, size: int) -> bytes | None:
    from PIL import Image

    large = wintypes.HICON()
    shell32.ExtractIconExW.argtypes = [wintypes.LPCWSTR, ctypes.c_int, ctypes.POINTER(wintypes.HICON),
                                       ctypes.POINTER(wintypes.HICON), ctypes.c_uint]
    if shell32.ExtractIconExW(exe, 0, ctypes.byref(large), None, 1) < 1 or not large.value:
        return None
    hdc = gdi32.CreateCompatibleDC(None)
    bmi = _BITMAPINFOHEADER(ctypes.sizeof(_BITMAPINFOHEADER), size, -size, 1, 32, 0, 0, 0, 0, 0, 0)
    bits = ctypes.c_void_p()
    gdi32.CreateDIBSection.restype = wintypes.HBITMAP
    gdi32.CreateDIBSection.argtypes = [wintypes.HDC, ctypes.c_void_p, ctypes.c_uint,
                                       ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.DWORD]
    hbmp = gdi32.CreateDIBSection(hdc, ctypes.byref(bmi), 0, ctypes.byref(bits), None, 0)
    old = gdi32.SelectObject(hdc, hbmp)
    user32.DrawIconEx.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int, wintypes.HICON, ctypes.c_int,
                                  ctypes.c_int, ctypes.c_uint, wintypes.HBRUSH, ctypes.c_uint]
    user32.DrawIconEx(hdc, 0, 0, large, size, size, 0, None, 3)  # DI_NORMAL
    raw = ctypes.string_at(bits, size * size * 4)
    gdi32.SelectObject(hdc, old)
    gdi32.DeleteObject(hbmp)
    gdi32.DeleteDC(hdc)
    user32.DestroyIcon.argtypes = [wintypes.HICON]
    user32.DestroyIcon(large)
    img = Image.frombuffer("RGBA", (size, size), raw, "raw", "BGRA", 0, 1)
    if not any(raw[3::4]):  # старые иконки без альфа-канала
        img.putalpha(255)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()
