"""
Tarayıcı eklentisinin indirmeleri uygulamaya gönderdiği yerel köprü.
Yalnızca 127.0.0.1 üzerinde dinler.

GET  /ping      -> {"app": "HizliIndir", "version": "..."}
POST /download  -> {"url", "filename", "referrer", "cookies", "userAgent"}
POST /media     -> {"pageUrl", "title", "streams": [{"url", "type"}], ...}
"""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Callable

VERSION = "1.4.0"
TOKEN_HEADER = "X-HizliIndir"


class _Handler(BaseHTTPRequestHandler):
    callback: Callable[[dict], None] = None  # type: ignore[assignment]

    def log_message(self, *args):
        pass

    def _send(self, code: int, obj: dict):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _allowed(self) -> bool:
        # Web sayfalarının bu porta istek atmasını engelle: eklenti özel
        # başlığı gönderir; sıradan bir sayfa bunu CORS ön kontrolü olmadan yapamaz.
        return self.headers.get(TOKEN_HEADER) == "1"

    def do_OPTIONS(self):
        self.send_response(403)
        self.end_headers()

    def do_GET(self):
        if self.path == "/ping" and self._allowed():
            self._send(200, {"app": "HizliIndir", "version": VERSION})
        else:
            self._send(404, {"error": "not found"})

    def do_POST(self):
        if self.path not in ("/download", "/media") or not self._allowed():
            self._send(404, {"error": "not found"})
            return
        try:
            n = int(self.headers.get("Content-Length", "0"))
            if n > 1_000_000:
                raise ValueError("too large")
            data = json.loads(self.rfile.read(n) or b"{}")
            if self.path == "/media":
                data["kind"] = "media"
                url = str(data.get("pageUrl") or "")
                streams = [x for x in data.get("streams") or []
                           if isinstance(x, dict) and str(x.get("url", "")).startswith(("http://", "https://"))]
                data["streams"] = streams[:30]
                if not url.lower().startswith(("http://", "https://")):
                    if not streams:
                        raise ValueError("invalid url")
                    data["pageUrl"] = ""
            else:
                url = str(data.get("url", ""))
                if not url.lower().startswith(("http://", "https://")):
                    raise ValueError("invalid url")
        except (ValueError, json.JSONDecodeError) as e:
            self._send(400, {"error": str(e)})
            return
        if self.callback:
            self.callback(data)
        self._send(200, {"ok": True})


class BridgeServer:
    def __init__(self, port: int, callback: Callable[[dict], None]):
        handler = type("Handler", (_Handler,), {"callback": staticmethod(callback)})
        self.httpd = ThreadingHTTPServer(("127.0.0.1", port), handler)
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    def start(self):
        self.thread.start()

    def stop(self):
        self.httpd.shutdown()
        self.httpd.server_close()
