# Strata Remote

**Use [Strata](https://github.com/Niko1221/Strata) from your phone.** The real Strata
app — same chats, same history, same model — in your pocket, plus a phone remote for
media keys and mouse on Windows. Everything stays on your local network: no cloud,
no relay, no external dependencies (Python standard library only).

| Strata on a phone | Phone remote (Windows) |
|---|---|
| ![Strata on phone](docs/screenshot-strata-phone.png) | ![Remote controls](docs/screenshot-remote.png) |

## What you get

- **The real Strata UI on your phone** — served from your own PC through a small
  local proxy, not a pixel mirror. Crisp, touch-friendly, live-streaming answers.
- **Shared history** — a conversation started on the phone is the same conversation
  on the desktop. One store, two devices.
- **Phone remote (Windows)** — play/pause, next/previous, volume, mute, a real
  touchpad (drag to move, tap to click, right-click) and lock workstation.
- **One-time pairing** — each device enters an access key once; afterwards it just works.

## Quick start (Windows)

1. Install Python 3.10+ — `winget install Python.Python.3.12` (or python.org,
   tick *Add python.exe to PATH*).
2. Double-click **`install.bat`** (or run `python server.py`).
3. The console prints your phone URL and access key (the key is also saved in
   `strata-key.txt`).
4. On your phone, same Wi-Fi: open the URL, paste the key once. **Done.**

Linux / macOS: `sh install.sh` — the Strata proxy works on any platform; the
phone-remote input (mouse/keyboard/media) is Windows-only.

Stop with `stop-server.bat` (it only ever touches the Strata Remote process),
or Ctrl+C in its console. Start again with `start-server.bat` or `install.bat`.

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
| Address stopped working | Your PC's IP changed; the console always prints the current one. |
| Strata restarted | Nothing to do: the proxy re-finds Strata and re-recovers the token by itself (first request may pause ~30 s). |

## Roadmap / contributing

Pull requests welcome, especially:

- **Linux token recovery** via `/proc/<pid>/environ` (Strata deletes the token from
  its own environment at startup, but the kernel's copy of the exec-time environment
  survives — a much simpler read than the Windows memory walk).
- **macOS** support (token recovery + remote input).
- QR-code pairing (scan instead of type).
- Upstream integration: a first-class "LAN / phone mode" in Strata itself. The
  architecture doc doubles as the proposal.

## Credits & license

Built for [Strata](https://github.com/Niko1221/Strata) by Niko1221 and contributors.
Strata Remote is an independent companion project — not an official Strata product.
Released under the [MIT License](LICENSE).