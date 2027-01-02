# Strata Remote

**Use [Strata](https://github.com/Niko1221/Strata) from your phone.** The real Strata
app — same chats, same history, same model — in your pocket. Everything stays on
your local network: no cloud, no relay, no pixel mirroring, no external
dependencies (Python standard library only).

![Strata on a phone](docs/screenshot-strata-phone.png)

## What you get

- **The real Strata UI on your phone** — served from your own PC through a small
  local proxy. Crisp, touch-friendly, live-streaming answers.
- **Shared history** — a conversation started on the phone is the same conversation
  on the desktop. One store, two devices.
- **One-time pairing** — each device enters an access key once; afterwards it just works.

## Quick start (Windows)

1. Install Python 3.10+ — `winget install Python.Python.3.12` (or python.org,
   tick *Add python.exe to PATH*).
2. Double-click **`install.bat`** (or run `python server.py`).
3. The console prints your phone URL and access key (the key is also saved in
   `strata-key.txt`).
4. On your phone, same Wi-Fi: open the URL, paste the key once. **Done.**

Linux / macOS: `sh install.sh` — the proxy works on any platform with Python 3
(window-token recovery is currently Windows-only; see the roadmap).

Stop with `stop-server.bat` (it only ever touches the Strata Remote process),
or Ctrl+C in its console. Start again with `start-server.bat` or `install.bat`.

### Auto-start at logon (optional)

Don't want to start anything by hand? Run **`install-autostart.bat`** once.
Strata Remote then starts silently in the background every time you log in to
Windows — no window, no admin rights, no Strata integration; the only things it
touches are its own folder and one entry in your Windows startup folder. Since
there is no console, the startup info (phone URL + access key) and the request
log go to **`strata-remote.log`** next to `server.py`. The proxy waits for
Strata and picks it up whenever you open it — even after a Strata update that
changes its port.

Remove it again with **`uninstall-autostart.bat`** (removes the startup entry
and stops the running instance).

### Install as an app on your phone

The proxy serves a small web-app manifest (icon, name, theme) with every page,
so the browser treats the Strata UI like an installable app:

- **iPhone (Safari):** open the URL → Share → **Add to Home Screen**. You get a
  standalone "Strata" icon (dark tile with strata layers); it opens full-screen
  without Safari chrome. The home-screen app keeps its own cookies, so enter
  the access key once inside it.
- **Android (Chrome):** open the URL → menu → **Add to Home screen**. The icon
  and name come from the manifest. A true full-screen *install* needs HTTPS,
  which the LAN-only `http://` proxy deliberately doesn't do — the home-screen
  shortcut is the honest trade-off.

The icons ship in `pwa/` (Strata's own artwork) and are served from
`/__pwa/`. `tools/make-icons.py` is a standard-library-only fallback
generator — note that running it *overwrites* the official icons.

### Android app (no browser bar)

Chrome only allows true full-screen *installs* over HTTPS, which this
LAN-only proxy deliberately doesn't do. So for a no-browser-chrome experience
there is `tools/build-android.ps1`: it builds **`StrataRemote.apk`**, a
full-screen WebView shell (no Gradle, no Android Studio — only a JDK 17 and
build-tools/platform zips under `..\.android-sdk\`). Copy `StrataRemote.apk`
to the phone and open it (allow "install unknown apps").

Nothing about your PC is baked into the APK, and nothing is ever broadcast:
on first launch the app asks for the server address (`http://<PC IP>:<Strata Remote Port>`)
and the access key, and remembers both. Long-press the screen to change them
(new PC IP, rotated key). The only network traffic is the WebView talking to
your own proxy — the key is never sent anywhere else.

## How it works (30-second version)

- The server finds Strata's local app server on your PC and proxies it to your
  LAN behind a per-device key gate.
- It recovers Strata's launch token for the proxied session so your phone is a
  fully authorized client — reads *and* writes — without weakening Strata's
  security for anybody else.
- It streams responses incrementally, so answers appear token-by-token on the phone.
- It patches two environment gaps in the pages it serves so sending works from a
  non-localhost origin (see [architecture](docs/architecture.md) — the secure-context
  story is the interesting one).

Details, design decisions and the full troubleshooting history:
[docs/architecture.md](docs/architecture.md).

## Security

- **LAN-only by design.** The server binds locally and is meant for trusted Wi-Fi.
  Don't port-forward it to the internet.
- **Per-device key** (`strata-key.txt`, generated on first start). Wrong key =
  nothing but the unlock form.
- **Strata's own guard stays intact.** The proxy authenticates with the launch
  token only for your proxied session; other clients still face Strata's rules.
- **Token recovery is local and read-only.** It inspects your own Strata process
  on your own machine; the token never leaves the PC.
- **No telemetry, no phone-home, no third-party packages.**

## Troubleshooting

| Symptom | Fix |
|---|---|
| Phone can't connect | Same Wi-Fi? URL typed with the `http://` prefix? Windows Firewall → allow Python (or re-run `install.bat` as administrator). |
| "Not saved or sent" card | Reload the Strata page — the fix ships inside the served page. |
| Address stopped working | Your PC's IP changed; the console (or `strata-remote.log` in auto-start mode) always prints the current one. |
| Strata restarted | Nothing to do: the proxy re-finds Strata and re-recovers the token by itself (first request may pause ~30 s). |
| No console window (auto-start) | Expected — `install-autostart.bat` runs it windowless. Everything it would print is in `strata-remote.log`; the key is also in `strata-key.txt`. |

## Roadmap / contributing

Pull requests welcome, especially:

- **Linux token recovery** via `/proc/<pid>/environ` (Strata deletes the token from
  its own environment at startup, but the kernel's copy of the exec-time environment
  survives — a much simpler read than the Windows memory walk).
- **macOS** support (token recovery).
- QR-code pairing (scan instead of type).
- Upstream integration: a first-class "LAN / phone mode" in Strata itself. The
  architecture doc doubles as the proposal.

## Credits & license

Built for [Strata](https://github.com/Niko1221/Strata) by Niko1221 and contributors.
Strata Remote is an independent companion project — not an official Strata product.
Released under the [MIT License](LICENSE).