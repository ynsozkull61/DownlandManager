"""HızlıIndir giriş noktası:  python -m hizliindir  [adres]"""
import json
import sys
import urllib.request

from PyQt6.QtWidgets import QApplication, QMessageBox

from .manager import Manager
from .bridge import BridgeServer, TOKEN_HEADER


def send_to_running(port: int, url: str | None) -> bool:
    """Uygulama zaten açıksa adresi ona gönderir."""
    try:
        req = urllib.request.Request(f"http://127.0.0.1:{port}/ping",
                                     headers={TOKEN_HEADER: "1"})
        urllib.request.urlopen(req, timeout=1).read()
    except Exception:  # noqa: BLE001
        return False
    if url:
        body = json.dumps({"url": url}).encode()
        req = urllib.request.Request(f"http://127.0.0.1:{port}/download", data=body,
                                     headers={TOKEN_HEADER: "1",
                                              "Content-Type": "application/json"})
        try:
            urllib.request.urlopen(req, timeout=2).read()
        except Exception:  # noqa: BLE001
            pass
    return True


def setup_logging():
    import logging
    import os
    from logging.handlers import RotatingFileHandler
    from .manager import app_data_dir
    h = RotatingFileHandler(os.path.join(app_data_dir(), "hizliindir.log"),
                            maxBytes=1_000_000, backupCount=1, encoding="utf-8")
    h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger("hizliindir")
    root.setLevel(logging.INFO)
    root.addHandler(h)


def main():
    setup_logging()
    url = next((a for a in sys.argv[1:] if a.lower().startswith(("http://", "https://"))), None)
    manager = Manager()
    port = int(manager.settings["bridge_port"])
    if send_to_running(port, url):
        return 0

    from .main_window import MainWindow, app_icon

    app = QApplication(sys.argv)
    app.setApplicationName("HızlıIndir")
    app.setQuitOnLastWindowClosed(False)
    app.setStyle("Fusion")
    app.setWindowIcon(app_icon())

    win = MainWindow(manager)
    try:
        bridge = BridgeServer(port, win.bridge_signals.request.emit)
        bridge.start()
    except OSError as e:
        QMessageBox.warning(win, "Tarayıcı köprüsü",
                            f"{port} portu açılamadı ({e}). Tarayıcı eklentisi çalışmayacak; "
                            "Ayarlar'dan başka bir port seçebilirsiniz.")
    if "--tray" not in sys.argv:
        win.show()
    if url:
        win.on_browser_request({"url": url})
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
