"""Tiny localhost web server for the client setup and retry pages.

The desktop client never needs a console or external browser. When the
configured office server is unreachable (or not configured yet), the native
window shows these friendly pages inside the same webview.
"""

from __future__ import annotations

import html
import json
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from desktop.config import client_app_url, normalize_server_url, save_client_config


def probe_server_health(server_url: str, timeout: float = 2.5) -> bool:
    """Return True when the office server answers a healthy /health check."""
    try:
        normalized = normalize_server_url(server_url)
    except ValueError:
        return False
    url = f"{normalized}/health"
    request = urllib.request.Request(url, headers={"Accept": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            if response.status != 200:
                return False
            raw = response.read(4096)
            if not raw:
                return True
            try:
                payload = json.loads(raw.decode("utf-8", errors="replace"))
            except json.JSONDecodeError:
                return True
            return payload.get("status") in (None, "ok", "healthy", "ready")
    except (urllib.error.URLError, OSError, ValueError):
        return False


_BASE_CSS = """
:root { color-scheme: light; }
* { box-sizing: border-box; }
body {
  margin: 0; min-height: 100vh; display: flex; align-items: center;
  justify-content: center; padding: 32px;
  font-family: "Segoe UI", system-ui, -apple-system, sans-serif;
  background: linear-gradient(165deg, #10253c 0%, #0a1a2b 48%, #030c16 100%);
  color: #0e2438;
}
.card {
  width: min(560px, 100%); background: #ffffff; border-radius: 22px;
  padding: 34px 34px 28px; box-shadow: 0 30px 70px -28px rgba(0,0,0,.7);
}
.brand { display: flex; align-items: center; gap: 14px; margin-bottom: 22px; }
.emblem {
  width: 52px; height: 52px; border-radius: 16px; display: flex;
  align-items: center; justify-content: center; font-size: 24px;
  background: linear-gradient(135deg, #ecd878, #c9a227 55%, #8a6d10);
  color: #0e2438; box-shadow: 0 6px 18px -4px rgba(201,162,39,.55);
}
.brand h1 { margin: 0; font-size: 19px; letter-spacing: -.01em; }
.brand p {
  margin: 2px 0 0; font-size: 10px; font-weight: 700;
  letter-spacing: .18em; text-transform: uppercase; color: #a8842a;
}
h2 { margin: 0 0 8px; font-size: 22px; }
p.lead { margin: 0 0 20px; color: #4b5b6b; line-height: 1.55; font-size: 14px; }
label { display: block; font-size: 13px; font-weight: 600; margin-bottom: 6px; }
input[type=text] {
  width: 100%; height: 44px; border-radius: 12px; border: 1px solid #cbd5e1;
  padding: 0 14px; font-size: 15px; color: #0e2438; background: #f8fafc;
}
input[type=text]:focus { outline: none; border-color: #c9a227; box-shadow: 0 0 0 3px rgba(201,162,39,.22); }
.hint { margin: 8px 0 18px; font-size: 12px; color: #64748b; line-height: 1.5; }
button, a.button {
  display: inline-flex; align-items: center; justify-content: center;
  height: 42px; padding: 0 20px; border-radius: 12px; font-size: 14px;
  font-weight: 600; cursor: pointer; text-decoration: none; border: 0;
  background: linear-gradient(180deg, #214266, #132840); color: #fff;
}
button:hover, a.button:hover { background: linear-gradient(180deg, #274f78, #18304a); }
a.secondary {
  display: inline-flex; height: 42px; align-items: center; padding: 0 16px;
  border-radius: 12px; border: 1px solid #cbd5e1; color: #0e2438;
  text-decoration: none; font-size: 14px; font-weight: 600; background: #fff;
}
a.secondary:hover { background: #f1f5f9; }
.actions { display: flex; flex-wrap: wrap; gap: 10px; margin-top: 18px; }
.alert {
  border-radius: 12px; padding: 12px 14px; font-size: 13px; line-height: 1.5;
  background: #fff7e6; border: 1px solid #f0d28a; color: #6b4e0a;
  margin-bottom: 18px;
}
.alert.error { background: #fef2f2; border-color: #fecaca; color: #991b1b; }
.spinner {
  width: 16px; height: 16px; border-radius: 50%;
  border: 2px solid rgba(255,255,255,.35); border-top-color: #fff;
  animation: spin 1s linear infinite;
}
@keyframes spin { to { transform: rotate(360deg); } }
.status { display: flex; align-items: center; gap: 10px; color: #4b5b6b; font-size: 13px; margin-top: 16px; }
.status .dot {
  width: 9px; height: 9px; border-radius: 50%; background: #f59e0b;
  box-shadow: 0 0 0 4px rgba(245,158,11,.18);
}
code { background: #f1f5f9; padding: 2px 6px; border-radius: 6px; font-size: 13px; }
"""

_BASE_HEAD = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Siri Samadhi Dhamma School</title>
<style>{_BASE_CSS}</style>
</head>
<body>
<div class="card">
  <div class="brand">
    <div class="emblem">&#9775;</div>
    <div>
      <h1>Siri Samadhi Dhamma School</h1>
      <p>Student Management &middot; Kandy</p>
    </div>
  </div>
"""

_BASE_FOOT = """
</div>
</body>
</html>
"""


def _render_setup(current_url: str = "", error: str = "") -> str:
    error_html = (
        f'<div class="alert error">{html.escape(error)}</div>' if error else ""
    )
    value = html.escape(current_url or "http://localhost:8000")
    cancel_html = (
        '<a class="secondary" href="/cancel">Cancel</a>' if current_url else ""
    )
    body = f"""
  <h2>Connect to your office server</h2>
  <p class="lead">
    Enter the address of the school&rsquo;s office computer. Ask your
    administrator if you are not sure. You only need to do this once on this
    computer.
  </p>
  {error_html}
  <form method="post" action="/save">
    <label for="server_url">Office server address</label>
    <input id="server_url" name="server_url" type="text" value="{value}"
      placeholder="http://192.168.1.20:8000" autocomplete="off" spellcheck="false" autofocus>
    <p class="hint">
      For a single-computer setup leave the default
      <code>http://localhost:8000</code>. On office computers, use the address
      shown on the office server (for example <code>http://192.168.1.20:8000</code>).
    </p>
    <div class="actions">
      <button type="submit">Save and connect</button>
      {cancel_html}
    </div>
  </form>
"""
    return _BASE_HEAD + body + _BASE_FOOT


def _render_retry(server_url: str, message: str = "") -> str:
    escaped_url = html.escape(server_url)
    detail = html.escape(
        message
        or "Check that the office computer is switched on, connected to the school network and that the Siri Samadhi server is running."
    )
    body = f"""
  <h2>Waiting for the office server</h2>
  <div class="alert">
    This computer cannot reach <strong>{escaped_url}</strong> right now.
    {detail}
  </div>
  <p class="lead">
    Your work is safe. Nothing is saved on this computer; all student records
    are stored on the office server. This window will connect automatically as
    soon as the server is available.
  </p>
  <div class="actions">
    <a class="button" href="/check">Try again now</a>
    <a class="secondary" href="/setup">Change server address</a>
  </div>
  <div class="status"><span class="dot"></span>Checking again automatically every 5 seconds&hellip;</div>
  <script>
    setTimeout(function () {{ window.location.href = "/check"; }}, 5000);
  </script>
"""
    return _BASE_HEAD + body + _BASE_FOOT


def _render_unreachable(server_url: str) -> str:
    escaped_url = html.escape(server_url)
    body = f"""
  <h2>Server address saved</h2>
  <div class="alert">
    The address <strong>{escaped_url}</strong> was saved, but the office server
    did not answer yet. Make sure the office computer is switched on and
    connected to the school network.
  </div>
  <div class="actions">
    <a class="button" href="/check">Try to connect again</a>
    <a class="secondary" href="/setup">Change server address</a>
  </div>
  <div class="status"><span class="dot"></span>Checking again automatically every 5 seconds&hellip;</div>
  <script>
    setTimeout(function () {{ window.location.href = "/check"; }}, 5000);
  </script>
"""
    return _BASE_HEAD + body + _BASE_FOOT


class SetupServer:
    """Serves setup/retry pages on a random loopback port."""

    def __init__(self, config_path: Path | None = None):
        self.config_path = config_path
        self._lock = threading.Lock()
        self._mode = "setup"  # "setup" | "retry"
        self._server_url = ""
        self._error = ""
        self._httpd: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    @property
    def local_url(self) -> str:
        if self._httpd is None:
            raise RuntimeError("Setup server is not running")
        host, port = self._httpd.server_address[:2]
        return f"http://{host}:{port}/"

    def set_state(
        self, mode: str, server_url: str = "", error: str = ""
    ) -> None:
        with self._lock:
            self._mode = mode
            self._server_url = server_url
            self._error = error

    def start(self) -> "SetupServer":
        if self._httpd is not None:
            return self
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format, *args):  # noqa: A002
                return

            def _send_html(self, body: str, status: int = 200) -> None:
                data = body.encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Frame-Options", "DENY")
                self.end_headers()
                self.wfile.write(data)

            def _redirect(self, location: str) -> None:
                self.send_response(302)
                self.send_header("Location", location)
                self.send_header("Content-Length", "0")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()

            def do_GET(self):  # noqa: N802
                parsed = urlparse(self.path)
                if parsed.path == "/":
                    with outer._lock:
                        mode = outer._mode
                        server_url = outer._server_url
                        error = outer._error
                    if mode == "retry":
                        self._send_html(_render_retry(server_url, error))
                    else:
                        self._send_html(_render_setup(server_url, error))
                    return
                if parsed.path == "/setup":
                    outer.set_state("setup", outer.current_url())
                    self._redirect("/")
                    return
                if parsed.path == "/cancel":
                    url = outer.current_url()
                    if url:
                        outer.set_state("retry", url)
                        if probe_server_health(url):
                            self._redirect(client_app_url(url, outer.local_url + "setup"))
                        else:
                            self._redirect("/")
                    else:
                        self._redirect("/")
                    return
                if parsed.path == "/check":
                    url = outer.current_url()
                    if url and probe_server_health(url):
                        self._redirect(client_app_url(url, outer.local_url + "setup"))
                    else:
                        outer.set_state(
                            "retry",
                            url,
                            "The office server did not answer. It may still be starting up.",
                        )
                        self._send_html(_render_retry(url))
                    return
                self._send_html("Not found", status=404)

            def do_POST(self):  # noqa: N802
                parsed = urlparse(self.path)
                if parsed.path != "/save":
                    self._send_html("Not found", status=404)
                    return
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                except ValueError:
                    length = 0
                if length <= 0 or length > 4096:
                    self._send_html(
                        _render_setup("", "Please enter a server address."),
                        status=400,
                    )
                    return
                raw = self.rfile.read(length).decode("utf-8", errors="replace")
                form = parse_qs(raw)
                submitted = (form.get("server_url") or [""])[0]
                try:
                    normalized = normalize_server_url(submitted)
                except ValueError as exc:
                    self._send_html(_render_setup(submitted, str(exc)), status=400)
                    return
                try:
                    save_client_config(normalized, outer.config_path)
                except OSError:
                    self._send_html(
                        _render_setup(
                            normalized,
                            "Could not save the setting. Please try again.",
                        ),
                        status=500,
                    )
                    return
                outer.set_state("retry", normalized)
                if probe_server_health(normalized):
                    self._redirect(client_app_url(normalized, outer.local_url + "setup"))
                else:
                    self._send_html(_render_unreachable(normalized))

        self._httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._httpd.daemon_threads = True
        self._thread = threading.Thread(
            target=self._httpd.serve_forever,
            name="siri-setup-server",
            daemon=True,
        )
        self._thread.start()
        return self

    def current_url(self) -> str:
        with self._lock:
            return self._server_url

    def get_mode(self) -> str:
        with self._lock:
            return self._mode

    def stop(self) -> None:
        httpd = self._httpd
        self._httpd = None
        if httpd is not None:
            try:
                httpd.shutdown()
            except Exception:
                pass
            httpd.server_close()
        thread = self._thread
        self._thread = None
        if thread is not None:
            thread.join(timeout=3)

    def __enter__(self) -> "SetupServer":
        return self.start()

    def __exit__(self, exc_type, exc, tb) -> None:
        self.stop()
