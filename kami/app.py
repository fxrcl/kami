"""Kami: точка входа. Django в фоновом потоке + окно pywebview (без браузера) + значок в трее."""
import ctypes
import logging
import os
import socket
import sys
import threading


def _elevate_if_needed() -> None:
    """TUN требует прав администратора: перезапускаемся с UAC-запросом."""
    if ctypes.windll.shell32.IsUserAnAdmin():
        return
    if getattr(sys, "frozen", False):
        exe, params = sys.executable, " ".join(f'"{a}"' for a in sys.argv[1:])
    else:
        exe, params = sys.executable, " ".join(f'"{a}"' for a in ["-m", "kami.app", *sys.argv[1:]])
    if ctypes.windll.shell32.ShellExecuteW(None, "runas", exe, params, os.getcwd(), 1) > 32:
        sys.exit(0)
    ctypes.windll.user32.MessageBoxW(None, "Kami нужны права администратора для работы TUN.", "Kami", 0x10)
    sys.exit(1)


def _single_instance() -> bool:
    ctypes.windll.kernel32.CreateMutexW(None, False, "Global\\KamiVPN")
    return ctypes.windll.kernel32.GetLastError() != 183  # ERROR_ALREADY_EXISTS


def _message(text: str, flags: int = 0x40) -> None:
    ctypes.windll.user32.MessageBoxW(None, text, "Kami", flags)


def main() -> None:
    _elevate_if_needed()
    from kami import paths

    paths.DATA_DIR.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(filename=paths.LOG_FILE, level=logging.INFO, encoding="utf-8",
                        format="%(asctime)s %(name)s %(levelname)s %(message)s")
    if not _single_instance():
        _message("Kami уже запущен — значок в трее рядом с часами.")
        return

    if "--diag" in sys.argv:
        from kami import diag
        args = [a for a in sys.argv[1:] if a != "--diag"]
        try:
            diag.main(args)
            _message(f"Диагностика завершена.\nОтчёт: {paths.DATA_DIR / 'diag' / 'report.txt'}")
        except Exception as e:  # отчёт всё равно частично записан
            logging.exception("diag")
            _message(f"Диагностика прервалась: {e}\nСм. {paths.LOG_FILE}", 0x10)
        return

    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "kami.web.settings")
    import django
    django.setup()

    from kami.core.engine import Engine
    from kami.web import views

    engine = Engine()
    views.ENGINE = engine
    engine.start()

    from django.core.wsgi import get_wsgi_application
    from waitress.server import create_server

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = create_server(get_wsgi_application(), host="127.0.0.1", port=port, threads=8)
    threading.Thread(target=server.run, daemon=True, name="web").start()

    import webview

    window = webview.create_window("Kami", f"http://127.0.0.1:{port}/", width=1040, height=700, min_size=(720, 480),
                                   background_color="#0a0710")
    quitting = threading.Event()

    def on_closing():
        # крестик прячет окно в трей: VPN продолжает работать
        if quitting.is_set():
            return True
        window.hide()
        return False

    window.events.closing += on_closing
    tray = _make_tray(window, quitting)

    try:
        webview.start(private_mode=False, storage_path=str(paths.DATA_DIR / "webview"))
    finally:
        if tray:
            tray.stop()
        engine.shutdown()
        server.close()


def _make_tray(window, quitting: threading.Event):
    """Значок в трее: «Открыть», «Выход». Двойной клик — открыть окно."""
    try:
        import pystray
        from PIL import Image

        from kami import paths
    except ImportError:
        logging.warning("pystray не установлен — трей отключён")
        return None

    def show(icon=None, item=None):
        window.show()
        window.restore()

    def quit_app(icon=None, item=None):
        quitting.set()
        icon.stop()
        window.destroy()

    image = Image.open(paths.STATIC_DIR / "tray.png")
    menu = pystray.Menu(pystray.MenuItem("Открыть kami", show, default=True),
                        pystray.MenuItem("Выход", quit_app))
    tray = pystray.Icon("kami", image, "kami", menu)
    tray.run_detached()
    return tray


if __name__ == "__main__":
    main()
