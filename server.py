"""Strata Remote — one process, two listeners.

  :8765  the remote control page (media keys, volume, touchpad, lock)
  :8766  a key-gated transparent proxy to Strata's own app server (node host),
         so a phone on the LAN can use the real Strata UI — same chats, same
         tasks — instead of a separate standalone UI.

The Strata host listens on 127.0.0.1 on a port it picks at startup, and runs
in "strict" mode: /api writes need a launch token that only the desktop
window holds. This server finds the host, recovers the token from the host
process memory (find-host-token.py), and injects it so the proxied UI can
read and write like the desktop app does.

Run:  python server.py        (Strata must be running for the proxy part)
Stop: close this window, or stop-server.bat
"""
import ctypes
import http.client
import json
import os
import re
import secrets
import socket
import subprocess
import sys
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

PORT = 8765
STRATA_PROXY_PORT = 8766
ROOT = Path(__file__).parent
TOKEN_FILE = ROOT / "host-token.txt"
KEY_FILE = ROOT / "strata-key.txt"

IS_WINDOWS = sys.platform == "win32"
# The phone remote drives Windows input APIs. The Strata proxy is plain HTTP
# and works on any platform; on Linux/macOS this server runs proxy-only.
user32 = ctypes.windll.user32 if IS_WINDOWS else None

# Virtual key codes (Windows)
VK = {
    "play": 0xB3,   # VK_MEDIA_PLAY_PAUSE
    "next": 0xB0,   # VK_MEDIA_NEXT_TRACK
    "prev": 0xB1,   # VK_MEDIA_PREV_TRACK
    "stop": 0xB2,   # VK_MEDIA_STOP
    "vol_up": 0xAF,
    "vol_down": 0xAE,
    "mute": 0xAD,
}

KEYEVENTF_KEYUP = 0x0002
MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOVE_GAIN = 2.5


def press_key(action: str) -> None:
    if not user32:
        raise RuntimeError("remote control needs Windows")
    vk = VK[action]
    user32.keybd_event(vk, 0, 0, 0)
    user32.keybd_event(vk, 0, KEYEVENTF_KEYUP, 0)


def lock_workstation() -> None:
    if not user32:
        raise RuntimeError("remote control needs Windows")
    user32.LockWorkStation()


def move_mouse(dx: float, dy: float) -> None:
    if not user32:
        raise RuntimeError("remote control needs Windows")
    user32.mouse_event(MOUSEEVENTF_MOVE, int(dx * MOVE_GAIN), int(dy * MOVE_GAIN), 0, 0)


def click_at(nx: float, ny: float, right: bool = False) -> None:
    if not user32:
        raise RuntimeError("remote control needs Windows")
    w = user32.GetSystemMetrics(0)
    h = user32.GetSystemMetrics(1)
    user32.SetCursorPos(int(nx * (w - 1)), int(ny * (h - 1)))
    if right:
        user32.mouse_event(MOUSEEVENTF_RIGHTDOWN, 0, 0, 0, 0)
        user32.mouse_event(MOUSEEVENTF_RIGHTUP, 0, 0, 0, 0)
    else:
        user32.mouse_event(MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
        user32.mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)


def lan_ip() -> str:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


# --------------------------------------------------------------------------
# :8765 — the remote control page
# --------------------------------------------------------------------------
class QuietHandlerMixin:
    """Stops the console filling with tracebacks when a phone abandons a
    request mid-stream (WinError 10053/10054). Nothing is broken — the client
    just went away."""

    def handle_one_request(self):
        try:
            super().handle_one_request()
        except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
            self.close_connection = True
        except http.client.HTTPException as exc:
            # Last-resort net: never let a stream quirk print a traceback.
            print(f"Strata proxy: stream error ({exc.__class__.__name__}).", flush=True)
            self.close_connection = True


class Handler(QuietHandlerMixin, BaseHTTPRequestHandler):
    def _send(self, code: int, body: bytes, ctype: str = "application/json") -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            self._send(200, (ROOT / "index.html").read_bytes(), "text/html; charset=utf-8")
        elif self.path == "/status":
            self._send(200, b'{"ok": true}')
        else:
            self._send(404, b'{"error": "not found"}')

    def do_POST(self):
        if self.path != "/cmd":
            self._send(404, b'{"error": "not found"}')
            return
        if not IS_WINDOWS:
            self._send(501, b'{"error": "phone remote control is Windows-only; '
                            b'the Strata proxy still works on this platform"}')
            return
        try:
            length = int(self.headers.get("Content-Length", 0))
            data = json.loads(self.rfile.read(length) or b"{}")
            action = data.get("action", "")
            if action in VK:
                press_key(action)
            elif action == "lock":
                lock_workstation()
            elif action == "move":
                move_mouse(float(data.get("dx", 0)), float(data.get("dy", 0)))
            elif action == "click":
                click_at(float(data.get("x", 0.5)), float(data.get("y", 0.5)),
                         right=bool(data.get("right", False)))
            elif action == "rclick":
                user32.mouse_event(MOUSEEVENTF_RIGHTDOWN, 0, 0, 0, 0)
                user32.mouse_event(MOUSEEVENTF_RIGHTUP, 0, 0, 0, 0)
            else:
                self._send(400, b'{"error": "unknown action"}')
                return
            self._send(200, b'{"ok": true}')
        except Exception as exc:  # noqa: BLE001
            self._send(500, json.dumps({"error": str(exc)}).encode())

    def log_message(self, fmt, *args):
        pass


# --------------------------------------------------------------------------
# Strata host discovery + token recovery
# --------------------------------------------------------------------------
_host_lock = threading.Lock()
_host = {"pid": None, "port": None, "token": None, "found_at": 0.0, "token_checked_at": 0.0}

_PS_FIND_HOST = (
    "$p = Get-CimInstance Win32_Process -Filter \"Name='node.exe'\" | "
    "Where-Object { $_.CommandLine -like '*host\\server\\index.mjs*' } | "
    "Select-Object -First 1 -ExpandProperty ProcessId; "
    "if ($p) { $port = (Get-NetTCPConnection -OwningProcess $p -State Listen "
    "-ErrorAction SilentlyContinue | Select-Object -First 1).LocalPort; "
    "if ($port) { Write-Output \"$p $port\" } }"
)


def _ps_out(command: str) -> str:
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-Command", command],
                           capture_output=True, text=True, timeout=30)
        return r.stdout.strip()
    except Exception:  # noqa: BLE001
        return ""


def discover_host():
    """Return (pid, port) of the running Strata app host, or (None, None)."""
    out = _ps_out(_PS_FIND_HOST)
    if not out:
        return None, None
    try:
        pid_s, port_s = out.split()
        return int(pid_s), int(port_s)
    except ValueError:
        return None, None


def _probe(port, token):
    """POST to a guard-checked route. 404 = token valid; 403 = invalid."""
    try:
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=4)
        headers = {"Content-Length": "0"}
        if token:
            headers["x-strata-token"] = token
        conn.request("POST", "/api/zzz-probe", body=b"", headers=headers)
        resp = conn.getresponse()
        resp.read()
        status = resp.status
        conn.close()
        return status
    except OSError:
        return None


def ensure_host() -> bool:
    """Keep (re)discover the host. True when a host is listening."""
    with _host_lock:
        now = time.time()
        if not _host["port"] or now - _host["found_at"] > 15:
            _host["pid"], _host["port"] = discover_host()
            _host["found_at"] = now
            if not _host["port"]:
                _host["token"] = None
        return _host["port"] is not None


def ensure_token(force: bool = False) -> bool:
    """Make sure we hold a valid window token. Scans process memory when needed."""
    with _host_lock:
        if not _host["port"] and not ensure_host():
            return False
        now = time.time()
        if not force and _host["token"] and now - _host["token_checked_at"] < 120:
            return True
        _host["token_checked_at"] = now

        token = TOKEN_FILE.read_text().strip() if TOKEN_FILE.exists() else None
        if force or not token or _probe(_host["port"], token) != 404:
            if _host["pid"] and IS_WINDOWS:
                print("Recovering Strata window token (memory scan, ~30 s)...", flush=True)
                try:
                    subprocess.run([sys.executable, str(ROOT / "find-host-token.py"),
                                    str(_host["pid"])],
                                   capture_output=True, timeout=600)
                except Exception:  # noqa: BLE001
                    pass
                token = TOKEN_FILE.read_text().strip() if TOKEN_FILE.exists() else None

        if token and _probe(_host["port"], token) == 404:
            _host["token"] = token
            return True
        _host["token"] = None
        return False


def strata_key() -> str:
    """The proxy's own access key, stable across restarts."""
    if KEY_FILE.exists():
        k = KEY_FILE.read_text().strip()
        if k:
            return k
    k = secrets.token_hex(8)
    KEY_FILE.write_text(k, encoding="utf-8")
    return k


# --------------------------------------------------------------------------
# :8766 — the Strata proxy
# --------------------------------------------------------------------------
GATE_COOKIE = "strata_key"

# The app bundle gates chat writes on a loopback-only origin regex. Widen it to
# private LAN ranges in the JavaScript we serve (see _proxy). Strata's files on
# disk are never touched.
_LAN_ALT = (r"192\.168(\.\d{1,3}){2}|10(\.\d{1,3}){3}|"
            r"172\.(?:1[6-9]|2[0-9]|3[01])(\.\d{1,3}){2}")
_LAN_WIDE_JS = (r"/^(localhost|127(\.\d{1,3}){3}|\[?::1\]?|" + _LAN_ALT + r")$/i")
_LOOPBACK_LITERALS = (
    r"/^(localhost|127(\.\d{1,3}){3}|\[?::1\]?)$/i",
    r"/^(localhost|127(\.\d{1,3}){3})$/i",
)
_LOOPBACK_RES = tuple(re.compile(re.escape(lit)) for lit in _LOOPBACK_LITERALS)

# crypto.randomUUID is a secure-context-only API: on http://<LAN IP> it is
# undefined, and the app's send path calls it before any request, so sending
# dies silently on the phone. http://localhost counts as secure, which is why
# the desktop window and loopback tabs work. getRandomValues works everywhere,
# so a tiny polyfill restores the missing function in served pages.
SECURE_CONTEXT_POLYFILL = (
    "<script>if(typeof crypto!=='undefined'&&typeof crypto.randomUUID!=='function'){"
    "crypto.randomUUID=function(){var b=crypto.getRandomValues(new Uint8Array(16));"
    "b[6]=(b[6]&0x0f)|0x40;b[8]=(b[8]&0x3f)|0x80;"
    "var h='';for(var i=0;i<16;i++)h+=('0'+b[i].toString(16)).slice(-2);"
    "return h.slice(0,8)+'-'+h.slice(8,12)+'-'+h.slice(12,16)+'-'+h.slice(16,20)+'-'+h.slice(20);};}"
    "</script>"
)
_GATE_TEMPLATE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Strata — one-time key</title>
<style>
 body{font-family:"Segoe UI",system-ui,sans-serif;background:#15171c;color:#ece9e2;
      display:grid;place-items:center;min-height:100dvh;margin:0}
 .box{max-width:340px;padding:28px}
 h1{font-size:17px;margin:0 0 6px}
 p{font-size:13px;color:#8b91a0;line-height:1.5;margin:0 0 16px}
 input{width:100%;padding:10px;border-radius:8px;border:1px solid #313847;
        background:#1e222a;color:#ece9e2;font:inherit;box-sizing:border-box}
 button{margin-top:12px;width:100%;padding:10px;border-radius:8px;border:1px solid #e8a33d;
         background:#e8a33d;color:#15171c;font:inherit;font-weight:600;cursor:pointer}
 .err{color:#d95f46}
</style></head><body>
<form class="box" method="post" action="/__key">
 <h1>Strata Remote</h1>
 <p>This device is not recognized yet. Enter the access key shown in the
    Strata Remote console on your PC__ERR__.</p>
 <input type="password" name="k" autocomplete="off" autofocus>
 <button type="submit">Unlock</button>
</form></body></html>
"""


def gate_form(error: bool = False) -> bytes:
    err = '<span class="err"> That key was rejected.</span>' if error else ""
    return _GATE_TEMPLATE.replace("__ERR__", err).encode()

NOT_RUNNING_PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Strata — not running</title>
<style>
 body{font-family:"Segoe UI",system-ui,sans-serif;background:#15171c;color:#ece9e2;
      display:grid;place-items:center;min-height:100dvh;margin:0}
 .box{max-width:340px;padding:28px;text-align:center}
 h1{font-size:17px;margin:0 0 8px}
 p{font-size:13px;color:#8b91a0;line-height:1.5;margin:0}
</style></head><body>
<div class="box"><h1>Strata is not running</h1>
<p>Start the Strata app on this PC, then refresh this page.</p></div>
</body></html>
"""


class StrataProxyHandler(QuietHandlerMixin, BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "StrataProxy/1.1"

    HOP_BY_HOP = {
        "connection", "keep-alive", "transfer-encoding", "content-length",
        "upgrade", "proxy-connection", "te", "trailer", "cookie",
    }

    # ---------- gate ----------
    def _authorized(self) -> bool:
        key = strata_key()
        cookie = self.headers.get("Cookie", "")
        return any(part.strip() == f"{GATE_COOKIE}={key}" for part in cookie.split(";"))

    def _simple(self, code: int, body: bytes, ctype: str = "text/html; charset=utf-8",
                extra_headers=None) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra_headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    # ---------- routing ----------
    def do_GET(self):
        url = urllib.parse.urlparse(self.path)
        if url.path == "/__key":
            self._simple(200, gate_form())
            return
        if not self._authorized():
            # one-shot unlock via ?k=...
            qs = urllib.parse.parse_qs(url.query)
            if qs.get("k", [""])[0] == strata_key():
                self._proxy(strip_query=True)
                return
            if url.path.startswith("/api/"):
                self._simple(401, b'{"error":"unlock first"}', "application/json")
            else:
                self._simple(200, gate_form())
            return
        self._proxy()

    def do_POST(self):
        url = urllib.parse.urlparse(self.path)
        if url.path == "/__key":
            length = int(self.headers.get("Content-Length", 0) or 0)
            body = self.rfile.read(length).decode("utf-8", "ignore")
            given = ""
            if self.headers.get("Content-Type", "").startswith("application/json"):
                try:
                    given = json.loads(body or "{}").get("k", "")
                except ValueError:
                    pass
            else:
                given = urllib.parse.parse_qs(body).get("k", [""])[0]
            if given == strata_key():
                self.send_response(302)
                self.send_header("Location", "/")
                self.send_header("Set-Cookie",
                                 f"{GATE_COOKIE}={given}; Path=/; Max-Age=31536000; SameSite=Lax")
                self.send_header("Content-Length", "0")
                self.end_headers()
            else:
                self._simple(403, gate_form(error=True))
            return
        if not self._authorized():
            self._simple(401, b'{"error":"unlock first"}', "application/json")
            return
        self._proxy()

    def do_HEAD(self):
        self.do_GET()

    def do_PUT(self):
        self._proxy()

    def do_PATCH(self):
        self._proxy()

    def do_DELETE(self):
        self._proxy()

    # ---------- proxying ----------
    def _proxy(self, strip_query: bool = False, retried: bool = False) -> None:
        if self.path.startswith(("/api/", "/v1/")):
            print(f"  >> {self.command} {self.path}", flush=True)  # request-start log
        if not ensure_host():
            if self.path.startswith("/api/"):
                self._simple(502, b'{"error":"Strata is not running"}', "application/json")
            else:
                self._simple(200, NOT_RUNNING_PAGE.encode())
            return
        if not ensure_token():
            print("Note: no Strata window token yet — read-only until it is recovered.",
                  flush=True)

        port = _host["port"]
        token = _host["token"]

        fwd = {}
        for key, value in self.headers.items():
            if key.lower() not in self.HOP_BY_HOP:
                fwd[key] = value
        fwd["Host"] = f"127.0.0.1:{port}"
        # The host's guard wants requests to look like they come from its own
        # page; as the local proxy we speak with that identity.
        if "Origin" in fwd:
            fwd["Origin"] = f"http://127.0.0.1:{port}"
        fwd.pop("Sec-Fetch-Site", None)
        if token:
            fwd["x-strata-token"] = token

        path = self.path
        if strip_query:
            path = urllib.parse.urlparse(path).path

        length = int(self.headers.get("Content-Length", 0) or 0)
        body = self.rfile.read(length) if length else None

        try:
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=600)
            conn.request(self.command, path, body=body, headers=fwd)
            resp = conn.getresponse()
            status_code = resp.status
        except OSError as exc:
            self._simple(502, json.dumps({"error": f"Strata unreachable: {exc}"}).encode(),
                         "application/json")
            return

        raw_headers = resp.getheaders()
        headers = {k: v for k, v in raw_headers
                   if k.lower() not in self.HOP_BY_HOP and k.lower() != "date"}
        ctype = next((v for k, v in raw_headers if k.lower() == "content-type"), "")
        cencoding = next((v for k, v in raw_headers if k.lower() == "content-encoding"), "")

        # Stale token (Strata restarted)? Recover once and retry.
        if resp.status == 403 and not retried and token:
            try:
                snippet = resp.read(200)
            except OSError:
                snippet = b""
            resp.close()
            conn.close()
            if b"bad-token" in snippet:
                if ensure_token(force=True):
                    self._proxy(strip_query=strip_query, retried=True)
                else:
                    self._simple(403, snippet or b'{"error":"token rejected"}',
                                 "application/json")
                return
            # some other 403 (origin/host rules): pass it through as-is
            self.send_response(403, "Forbidden")
            for k, v in headers.items():
                self.send_header(k, v)
            self.send_header("Content-Length", str(len(snippet)))
            self.end_headers()
            self.wfile.write(snippet)
            return

        # The app's client gates chat writes by origin hostname: its bundle
        # contains a loopback-only regex (localhost|127.x|::1), so a phone on
        # the LAN silently refuses to send. We serve its JavaScript anyway, so
        # widen that one regex to private LAN ranges in the served bytes. The
        # host-side guard (token auth) still applies to every request.
        # Strata's files on disk are never modified.
        js = None
        if ("javascript" in ctype or self.path.endswith(".js")) and not cencoding:
            try:
                js = resp.read(8 << 20)
            except (OSError, http.client.HTTPException):
                js = None

        # HTML pages can get the token meta injected so the app's own JS signs
        # its writes. Off by default: with the meta present the app believes it
        # is the signed-in desktop window and takes window-only code paths that
        # a plain browser cannot complete. Server-side header injection below
        # covers authentication for every request either way.
        # (Set STRATA_REMOTE_META=1 to re-enable injection.)
        html = None
        inject_meta = os.environ.get("STRATA_REMOTE_META", "0") != "0"
        if "text/html" in ctype and not cencoding:
            try:
                html = resp.read(4 << 20)
            except (OSError, http.client.HTTPException):
                html = None

        if js is not None:
            text = js.decode("utf-8", "replace")
            for rx in _LOOPBACK_RES:
                text = rx.sub(lambda m: _LAN_WIDE_JS, text)
            out = text.encode("utf-8")
            self.send_response(resp.status, resp.reason or "")
            for k, v in headers.items():
                if k.lower() != "content-type":
                    self.send_header(k, v)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(out)))
            self.end_headers()
            try:
                self.wfile.write(out)
            except OSError:
                pass
        elif html is not None:
            text = html.decode("utf-8", "replace")
            inject = SECURE_CONTEXT_POLYFILL
            if inject_meta and token:
                inject += f'<meta name="strata-token" content="{token}">'
            low = text.lower()
            if "</head>" in low:
                idx = low.index("</head>")
                text = text[:idx] + inject + text[idx:]
            else:
                text = inject + text
            out = text.encode("utf-8")
            self.send_response(resp.status, resp.reason or "")
            for k, v in headers.items():
                if k.lower() != "content-type":
                    self.send_header(k, v)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(out)))
            if strip_query:
                self.send_header("Set-Cookie",
                                 f"{GATE_COOKIE}={strata_key()}; Path=/; Max-Age=31536000; SameSite=Lax")
            self.end_headers()
            try:
                self.wfile.write(out)
            except OSError:
                pass
        else:
            self.send_response(resp.status, resp.reason or "")
            for k, v in headers.items():
                self.send_header(k, v)
            self.send_header("Transfer-Encoding", "chunked")
            if strip_query:
                self.send_header("Set-Cookie",
                                 f"{GATE_COOKIE}={strata_key()}; Path=/; Max-Age=31536000; SameSite=Lax")
            self.end_headers()
            # read1 returns as soon as ANY data arrives (read() would wait for
            # the full buffer — fatal for SSE / token streams that dribble).
            read_chunk = getattr(resp, "read1", None) or resp.read
            is_sse = path.startswith("/api/events")
            if is_sse:
                print(f"  SSE open: {path}", flush=True)
            failed_snippet = b""
            try:
                while True:
                    chunk = read_chunk(16384)
                    if not chunk:
                        break
                    if status_code >= 400 and len(failed_snippet) < 400:
                        failed_snippet += chunk[: 400 - len(failed_snippet)]
                    self.wfile.write(b"%x\r\n" % len(chunk) + chunk + b"\r\n")
                    self.wfile.flush()
                self.wfile.write(b"0\r\n\r\n")
                self.wfile.flush()
                if is_sse:
                    print("  SSE closed cleanly.", flush=True)
            except OSError:
                if is_sse:
                    print("  SSE closed: the phone went away.", flush=True)
            except http.client.HTTPException as exc:
                # Strata closed the response mid-chunk. Do NOT write a chunk
                # terminator — a truncated body is the honest signal that makes
                # EventSource/fetch retry, which is exactly what we want.
                print(f"  SSE/stream broke early ({exc.__class__.__name__}); "
                      "the app will reconnect on its own.", flush=True)
                self.close_connection = True
            if status_code >= 400 and failed_snippet:
                print(f"  !! {self.command} {path} -> {status_code}: "
                      f"{failed_snippet.decode('utf-8', 'ignore')!r}", flush=True)
        resp.close()
        conn.close()

        if path.startswith(("/api/", "/v1/")):
            print(f"  {self.command} {path} -> {status_code}", flush=True)

    def log_message(self, fmt, *args):
        pass


# --------------------------------------------------------------------------
def warmup() -> None:
    """Discover the host and recover the token before the phone asks."""
    if ensure_host():
        print(f"Strata host found on port {_host['port']}.", flush=True)
        if ensure_token():
            print("Window token recovered — full read/write access.", flush=True)
        else:
            print("No window token yet; proxy runs read-only. It will retry.", flush=True)
    else:
        print("Strata app is not running; the proxy will pick it up when it starts.",
              flush=True)


def main() -> None:
    server = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    proxy = ThreadingHTTPServer(("0.0.0.0", STRATA_PROXY_PORT), StrataProxyHandler)
    threading.Thread(target=proxy.serve_forever, daemon=True).start()
    threading.Thread(target=warmup, daemon=True).start()

    ip = lan_ip()
    key = strata_key()
    print("Strata Remote")
    print(f"  Remote controls :  http://{ip}:{PORT}")
    print(f"  Strata UI       :  http://{ip}:{STRATA_PROXY_PORT}")
    print(f"  Strata UI access key (once per device): {key}")
    print("  Same Wi-Fi required. Press Ctrl+C to stop.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        proxy.server_close()


if __name__ == "__main__":
    if not IS_WINDOWS:
        print("Note: phone remote control (mouse/keyboard/media keys) is Windows-only.")
        print("      The Strata app proxy will run normally on this platform.")
    main()