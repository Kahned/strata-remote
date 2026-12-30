# Strata Remote — architecture notes

Everything Strata Remote does to the Strata app, and why it does it that way.
Written so a contributor (or the Strata author) can audit or upstream it.

## Shape of the system

One Python process (standard library only), one listener on port **8766**: a
key-gated transparent reverse proxy to Strata's app server.

Discovery: the Strata desktop shell starts a Node "app host"
(`host/server/index.mjs`) on a **random loopback port** each launch. The proxy finds
it by scanning for that command line (`Win32_Process` on Windows) and then asking
which port that PID listens on. Nothing is hardcoded; Strata restarts are absorbed.

## Strata's security model (and how the proxy fits)

The app host listens on `127.0.0.1` only and runs a request guard:

1. **Host header** must name a loopback name (DNS-rebinding protection).
2. **Origin** of `/api` requests must be the app's own page.
3. **Sec-Fetch-Site** cross-site/same-site requests are refused.
4. **Writes** from a browser must carry `x-strata-token` — the *window token*, a
   secret the desktop shell creates at launch and hands only to the app window.
5. `/v1` (the OpenAI-style API) is the only origin-agnostic surface.

The proxy satisfies 1–3 by presenting itself as the app's own page
(`Host`/`Origin` rewritten to the loopback origin it talks to; `Sec-Fetch-Site`
dropped), and 4 by injecting the recovered window token into every forwarded
request. Strata's rules are untouched for every other client; the proxy is simply
another (authorized) client — your phone.

## Recovering the window token

The window token is **deleted from the host process environment at startup**
(`delete process.env.STRATA_WINDOW_TOKEN`), so it is not readable from any config
file. On Windows it still lives in the process heap (the guard object), so
`find-host-token.py`:

1. walks every committed+readable memory region of the host process (PEB walk via
   `NtQueryInformationProcess`, then `VirtualQueryEx`/`ReadProcessMemory`),
2. extracts 64-char hex candidates,
3. **validates each candidate against the live API** — a wrong token gets `403`,
   the real one passes the guard and gets `404` on an unknown route.

Validation-by-probe means false positives are impossible. The token is written to
`host-token.txt` (gitignored) and re-recovered automatically whenever the host
restarts (detected via `403 bad-token` or a changed port).

*Linux note for contributors:* Strata's `delete process.env.…` only changes Node's
copy; the kernel's exec-time environment copy in `/proc/<pid>/environ` still holds
the token — a one-line read, no memory walking needed.

## Streaming: why `read()` was fatal

The app's live updates are Server-Sent Events (`/api/events`) and answer tokens
stream over the chat POST. The first proxy version relayed with `resp.read(16384)`,
which blocks until 16 KB accumulate — small, continuous SSE frames never reached the
phone, the app concluded it was disconnected, and queued sends as "Not saved or
sent". `resp.read1()` returns as soon as *any* data arrives; that single change made
the phone feel live.

## The secure-context trap (the long one)

Symptom: from `http://localhost:8766` everything worked; from
`http://192.168.x.x:8766` (the phone) pressing send did **nothing** — no request, no
error, just the unsent-message card.

Cause: the app generates message ids with `crypto.randomUUID()`, which browsers
expose **only in secure contexts**. `http://localhost` counts as secure;
`http://192.168.x.x` does not. The call throws before any fetch, the handler dies
silently, and the UI shows "Not saved or sent". The desktop window worked because
it runs on a loopback origin.

Fix: the proxy injects a four-line polyfill into the HTML it serves
(`crypto.randomUUID` built from `crypto.getRandomValues`, available everywhere).
Strata's files on disk are never modified; the patch dies with the proxy process.

This is also the strongest argument for upstreaming: **any LAN or phone access to a
loopback-only web app hits this wall**, and the app could simply not depend on a
secure-context-only API for ids (or detect and degrade).

## Desktop-only controls on remote pages

Folder pickers open a window **on the PC's screen** — useless (and confusing) from
a phone, where the dialog appears on the PC nobody is looking at. Strata already
knows this: `folder-pick.ts` gates its Skills folder button behind
`pageIsOnThisComputer()` (a loopback-only hostname test) and shows "Open Strata on
that computer" instead. Three more controls are *not* gated upstream — the chat
folder pill, the composer folder chip and the sidebar "Add a workspace folder"
button — so the proxy injects a small script that hides exactly those, plus the
desktop window controls (minimize / maximize / close, which drive the PC's shell
over `/api/shell/window` and overflow a phone-width title bar), on non-localhost
pages (CSS hooks from the app's component tree; the sidebar rule is
locale-independent because it keys off the icon href, not the translated title).
An early proxy version widened Strata's loopback regex instead, which accidentally
re-enabled the Skills button on phones; that widening was removed — the proxy no
longer rewrites JavaScript at all. Workspaces are therefore created on the PC and
used from the phone, which is also the intended Strata workflow.

## Deliberate non-goals

- **No pixel mirroring.** The app already is a web app; proxying it beats streaming
  pixels in crispness, latency and battery.
- **No cloud relay / tunnels.** Your chats stay on your LAN.
- **No writes to Strata's installation.** Everything is a proxy-time adjustment.
- **No weakening of Strata's guard** for other clients.

## File map

| File | Role |
|---|---|
| `server.py` | The proxy: discovery, token recovery, gate, polyfill, remote-UI adjustments, streaming |
| `find-host-token.py` | Windows memory scan + probe validation for the window token |
| `install.bat` / `install.sh` | One-command setup (firewall rule on Windows, proxy-only elsewhere) |
| `start-server.bat` / `stop-server.bat` | Run / stop (stop is port-scoped: it can never kill unrelated processes) |
| `tools/screenshot.cjs` | Dev tool: README screenshots via headless Chromium |
| `docs/` | This file + screenshots |