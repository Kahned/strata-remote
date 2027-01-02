"""Strata Remote — put the Strata app on your phone over your local network.

A single, key-gated reverse proxy to Strata's own app server (the Node "app
host" that listens on a random loopback port), so a phone on the same Wi-Fi
can use the real Strata UI — same chats, same history — with no cloud relay
and no pixel mirroring.

The server:
  * discovers the Strata app host (PID + port) and re-discovers it after
    Strata restarts,
  * recovers Strata's launch token (find-host-token.py) so the proxied
    session is fully authorized, without weakening Strata's guard for
    anybody else,
  * streams responses incrementally so answers appear live on the phone,
  * injects a tiny secure-context polyfill into served pages (the app's
    crypto.randomUUID use breaks non-localhost origins), and hides the
    desktop-only folder controls on pages opened from other devices,
  * gates access with a per-device pairing key (strata-key.txt).

Run:  python server.py        (Strata must be running)
Stop: close this window, or stop-server.bat
"""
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

PORT = 8766
ROOT = Path(__file__).parent
TOKEN_FILE = ROOT / "host-token.txt"
KEY_FILE = ROOT / "strata-key.txt"
LOG_FILE = ROOT / "strata-remote.log"

# Running under pythonw (no console, e.g. the optional logon autostart task):
# sys.stdout/sys.stderr are None, so log to a file instead of printing into
# the void. Console mode (start-server.bat / python server.py) is unchanged.
HEADLESS = sys.stdout is None
if HEADLESS:
    if LOG_FILE.exists() and LOG_FILE.stat().st_size > 1_000_000:
        LOG_FILE.replace(LOG_FILE.with_name(LOG_FILE.name + ".1"))
    _log = open(LOG_FILE, "a", encoding="utf-8", buffering=1)
    sys.stdout = sys.stderr = _log
    print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] Strata Remote starting "
          f"(no console — logging to {LOG_FILE.name}).", flush=True)

IS_WINDOWS = sys.platform == "win32"

# Windows: console child apps (powershell.exe, python.exe) must never create a
# console window of their own. A windowless (pythonw) parent has no console to
# share, so without this flag every discovery/scan spawn pops a new
# focus-stealing terminal window. The constant does not exist on other
# platforms, hence getattr with 0.
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _console_python() -> str:
    """python.exe even when running under pythonw, so spawned scripts behave
    identically in console and headless mode (their output is piped either
    way)."""
    exe = sys.executable
    if exe.lower().endswith("pythonw.exe"):
        alt = os.path.join(os.path.dirname(exe), "python.exe")
        if os.path.exists(alt):
            return alt
    return exe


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
# Strata host discovery + token recovery
# --------------------------------------------------------------------------
_host_lock = threading.Lock()
_host = {"pid": None, "port": None, "token": None, "found_at": 0.0, "token_checked_at": 0.0}

_PS_FIND_HOST = (
    "$p = Get-CimInstance Win32_Process -Filter \"Name='node.exe'\" | "
    "Where-Object { $_.CommandLine -like '*host\\server\\index.mjs*' } | "
    "Select-Object -First 1 -ExpandProperty ProcessId; "
    "if ($p) { $ports = @(Get-NetTCPConnection -OwningProcess $p -State Listen "
    "-ErrorAction SilentlyContinue | Select-Object -ExpandProperty LocalPort); "
    "if ($ports) { Write-Output ((@($p) + $ports) -join ' ') } }"
)


def _ps_out(command: str) -> str:
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-Command", command],
                           capture_output=True, text=True, timeout=30,
                           creationflags=_NO_WINDOW)
        return r.stdout.strip()
    except Exception:  # noqa: BLE001
        return ""


def _serves_ui(port) -> bool:
    """True when this port is the app host's UI port (GET /api/health -> 200).
    This build may listen on several ports; only one serves the app."""
    try:
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=4)
        conn.request("GET", "/api/health")
        resp = conn.getresponse()
        resp.read()
        ok = resp.status == 200
        conn.close()
        return ok
    except OSError:
        return False


def discover_host():
    """Return (pid, port) of the running Strata app host, or (None, None)."""
    out = _ps_out(_PS_FIND_HOST)
    if not out:
        return None, None
    try:
        parts = out.split()
        pid = int(parts[0])
        ports = [int(x) for x in parts[1:]]
    except ValueError:
        return None, None
    for port in ports:
        if _serves_ui(port):
            return pid, port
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


def _port_alive(port) -> bool:
    """Cheap TCP check: is something still listening on the cached port?"""
    try:
        with socket.create_connection(("127.0.0.1", int(port)), timeout=1):
            return True
    except (OSError, ValueError):
        return False


def ensure_host() -> bool:
    """Keep (re)discover the host. True when a host is listening."""
    with _host_lock:
        now = time.time()
        if _host["port"]:
            # A cached port that still accepts connections is still Strata.
            # Only pay for PowerShell discovery when the port died (Strata
            # restarted -> detected on the very next request) or it has not
            # been re-validated for 5 minutes.
            if _port_alive(_host["port"]) and now - _host["found_at"] < 300:
                return True
        elif now - _host["found_at"] < 15:
            # Strata is absent; do not hammer discovery while the phone polls.
            return False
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
                    subprocess.run([_console_python(), str(ROOT / "find-host-token.py"),
                                    str(_host["pid"])],
                                   capture_output=True, timeout=600,
                                   creationflags=_NO_WINDOW)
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
# The proxy
# --------------------------------------------------------------------------
GATE_COOKIE = "strata_key"

# We deliberately do NOT rewrite the app's JavaScript. The bundle's only
# loopback-only gate (folder-pick.ts, pageIsOnThisComputer) is Strata's own
# protection: folder windows open on the PC's screen, so pages opened from
# another device cannot use them. An early version of this proxy widened that
# regex to LAN ranges, which re-enabled desktop-only folder controls on the
# phone - clicking them popped a dialog on the PC. Remote-origin adjustments
# are done with REMOTE_UI_ADJUST below instead: it only hides controls whose
# target is the PC. Strata's files on disk are never touched either way.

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

# Controls whose target is the PC are dead ends on a phone. Folder pickers open
# a window on the PC's screen; the desktop window controls (minimize / maximize /
# close) drive the shell over /api/shell/window, so from a phone they can put
# the PC's window into a state it cannot leave, and close can quit the app on
# the PC — and the close button overflows a phone-width title bar anyway. Strata
# hides its own Skills folder button on non-localhost pages
# (pageIsOnThisComputer), but the chat folder pill, the composer folder chip,
# the sidebar "Add a workspace folder" button and the window controls are not
# gated upstream, so on remote pages we hide those with injected CSS. Localhost
# pages are untouched. The hooks (chat-folder-pill, folderchip, #app-sidebar
# .ws__head + the folder-plus icon href, .window-titlebar__controls) come from
# the app's own component tree and survive minification; the icon href is not
# translated, so the sidebar rule is locale-independent.
REMOTE_UI_ADJUST = """<script>
(function () {
  try {
    if (/^(localhost|127(\\.\\d{1,3}){3}|\\[?::1\\])$/i.test(location.hostname)) return;
    var css = "button.chat-folder-pill,.folderchip{display:none!important}"
      + "#app-sidebar .ws__head button:has(use[href*='#i-folder-plus']){display:none!important}"
      + ".window-titlebar__controls{display:none!important}";
    function srRemoteAdjust() {
      var s = document.getElementById("sr-remote-css");
      if (!s) {
        s = document.createElement("style");
        s.id = "sr-remote-css";
        s.textContent = css;
        document.head.appendChild(s);
      }
    }
    srRemoteAdjust();
    new MutationObserver(srRemoteAdjust).observe(document.documentElement, { childList: true, subtree: true });
  } catch (e) { /* never break the page */ }
})();
</script>"""

# --------------------------------------------------------------------------
# PWA: "install as an app" support
# --------------------------------------------------------------------------
# Icons and the manifest live in pwa/ (regenerate with tools/make-icons.py)
# and are served from /__pwa/, ungated like /__key: they hold nothing secret.
# Over http://<LAN IP> browsers cannot complete a full PWA install (that needs
# HTTPS), but the injected head tags still give Android's "Add to Home screen"
# a proper name and icon, and give iOS a real standalone home-screen app via
# apple-mobile-web-app-capable + apple-touch-icon. Note: home-screen apps keep
# their own cookie jar, so the access key is entered once inside the app.
PWA_DIR = ROOT / "pwa"

PWA_MANIFEST = """{
  "name": "Strata",
  "short_name": "Strata",
  "description": "Strata on your phone, served from your own PC.",
  "start_url": "/",
  "scope": "/",
  "display": "standalone",
  "background_color": "#0e1113",
  "theme_color": "#0e1113",
  "icons": [
    {"src": "/__pwa/icon-192.png", "sizes": "192x192", "type": "image/png"},
    {"src": "/__pwa/icon-512.png", "sizes": "512x512", "type": "image/png"},
    {"src": "/__pwa/maskable-512.png", "sizes": "512x512", "type": "image/png", "purpose": "maskable"}
  ]
}"""

# Strata's own pages already carry their <link rel="manifest"> and
# <link rel="apple-touch-icon"> (pointing at the desktop app's assets, whose
# manifest has no standalone/start_url). Two manifests or two touch icons in
# one document make browsers pick the first one, which is often not the one we
# intend, and can leave "Add to Home screen" with a grey placeholder. Drop
# theirs so only ours remain.
_PWA_LINK_RE = re.compile(r"<link\b[^>]*>", re.IGNORECASE)


def _drop_their_pwa_links(text: str) -> str:
    def keep(m):
        tag = m.group(0).lower()
        if "manifest" in tag or "apple-touch-icon" in tag:
            return ""
        return m.group(0)
    return _PWA_LINK_RE.sub(keep, text)


PWA_HEAD = (
    '<link rel="manifest" href="/__pwa/manifest.json">'
    '<meta name="theme-color" content="#0e1113">'
    '<meta name="mobile-web-app-capable" content="yes">'
    '<meta name="apple-mobile-web-app-capable" content="yes">'
    '<meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">'
    '<meta name="apple-mobile-web-app-title" content="Strata">'
    '<link rel="apple-touch-icon" href="/__pwa/apple-touch-icon.png">'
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
    # PWA tags here too: a shortcut created from the unlock page must still
    # get the icon, otherwise the phone stores a grey placeholder.
    err = '<span class="err"> That key was rejected.</span>' if error else ""
    return _GATE_TEMPLATE.replace("__ERR__", err).replace(
        "</head>", PWA_HEAD + "</head>").encode()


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

    # ---------- PWA assets ----------
    _PWA_TYPES = {
        "manifest.json": "application/manifest+json; charset=utf-8",
        "icon-192.png": "image/png",
        "icon-512.png": "image/png",
        "maskable-512.png": "image/png",
        "apple-touch-icon.png": "image/png",
    }

    def _serve_pwa(self, path: str) -> None:
        name = path[len("/__pwa/"):]
        ctype = self._PWA_TYPES.get(name)
        if not ctype:
            self._simple(404, b"not found", "text/plain; charset=utf-8")
            return
        if name == "manifest.json":
            self._simple(200, PWA_MANIFEST.encode(), ctype)
            return
        try:
            self._simple(200, (PWA_DIR / name).read_bytes(), ctype)
        except OSError:
            self._simple(404, b"icon missing - run tools/make-icons.py",
                         "text/plain; charset=utf-8")

    # ---------- routing ----------
    def do_GET(self):
        url = urllib.parse.urlparse(self.path)
        if url.path == "/__key":
            self._simple(200, gate_form())
            return
        if url.path.startswith("/__pwa/"):
            self._serve_pwa(url.path)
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
                self._simple(200, NOT_RUNNING_PAGE.replace(
                    "</head>", PWA_HEAD + "</head>").encode())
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

        # HTML pages get the secure-context polyfill and the remote-UI adjust
        # script injected. (The optional token meta injection is off by default:
        # with the meta present the app believes it is the signed-in desktop
        # window and takes window-only code paths a plain browser cannot
        # complete. Header injection below covers authentication either way.
        # STRATA_REMOTE_META=1 re-enables it.)
        html = None
        inject_meta = os.environ.get("STRATA_REMOTE_META", "0") != "0"
        if "text/html" in ctype and not cencoding:
            try:
                html = resp.read(4 << 20)
            except (OSError, http.client.HTTPException):
                html = None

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

        if html is not None:
            text = _drop_their_pwa_links(html.decode("utf-8", "replace"))
            inject = SECURE_CONTEXT_POLYFILL + PWA_HEAD + REMOTE_UI_ADJUST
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
    try:
        server = ThreadingHTTPServer(("0.0.0.0", PORT), StrataProxyHandler)
    except OSError as exc:
        print(f"Could not listen on port {PORT}: {exc} — is another Strata "
              "Remote instance already running?", flush=True)
        sys.exit(1)
    threading.Thread(target=warmup, daemon=True).start()

    ip = lan_ip()
    key = strata_key()
    print("Strata Remote")
    print(f"  Strata UI :  http://{ip}:{PORT}")
    print(f"  Access key (once per device): {key}")
    print("  Same Wi-Fi required. " +
          ("Stop with stop-server.bat." if HEADLESS else "Press Ctrl+C to stop."))
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()