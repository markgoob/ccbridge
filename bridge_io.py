"""File-level primitives shared by the ccbridge clients (protocol v2).

Standard library plus ctypes, Windows only. Nothing here knows the request
format; allegro_eval builds on these to write, serialize, withdraw and
diagnose requests.

    default_iodir      <USERPROFILE>/.ccbridge/<computer name>, or ""
    client_lock        byte lock on <iodir>/client.lock, serializes clients
    atomic_write       tmp file + os.replace, so a poller never sees half a file
    remove_with_retry  delete with a short retry budget -> removed|absent|held
    holders            which processes hold a file (Restart Manager, read-only)
    read_state         parse poller.state strictly
    read_owner         owner.lock: the owner's token and who holds the file
    running_allegro    pid / path / start time of every local allegro.exe
    load_client_state, save_client_state   client.state.json
    sweep_tmp          remove this protocol's stale client tmp files

Trust boundary: whoever can write the IO directory can run SKILL in the user's
Allegro. The default directory is inside the user's own profile, which other
ordinary accounts cannot write; --iodir may name a directory with wider
permissions, and any program of the same user can write either one. Values
read from those files are therefore parsed strictly (fixed patterns,
enumerated reasons, capped lengths) and anything quoted back to a caller is
labelled unverified. They feed diagnostics only and are never executed.

Line ends: SKILL's outfile ports write CR LF on Windows (measured on 17.4), so
every SKILL-written file is read through read_skill_text, which turns CR LF
into LF before anything parses it.

Test safety: with CCBRIDGE_TEST=1 in the environment every function that
takes a path raises LiveDirRefused for anything under C:\\SPB_Data or under the
<USERPROFILE>\\.ccbridge tree this module saw when it was loaded, so an offline
test run cannot touch the live bridge. Production never sets it. The guard
also recognises the \\\\?\\ and \\\\.\\ prefixed forms and loopback UNC paths to an
admin share of this machine (\\\\localhost\\c$\\..., \\\\127.0.0.1\\c$\\...,
\\\\::1\\c$\\..., \\\\<computername>\\c$\\...). It does NOT recognise a mapped drive
letter that points back at this machine: that needs a network query per call
and is left to the tests' own rule that every IO directory is a fresh
directory under tempfile.gettempdir().
"""

from __future__ import annotations

import contextlib
import ctypes
import json
import math
import msvcrt
import os
import re
import socket
import subprocess
import sys
import threading
import time

LOCK_NAME = "client.lock"
OWNER_LOCK = "owner.lock"     # held open by the one Allegro that runs requests
STATE_JSON = "client.state.json"
LOCK_OFFSET = 0x100000        # the locked byte; the holder text lives at 0
HOLDER_READ_CAP = 256
OWNER_READ_CAP = 256
STATE_READ_CAP = 8192
STATE_JSON_CAP = 65536
RETRY_STEP = 0.05

TEST_ENV = "CCBRIDGE_TEST"
LIVE_ROOT = r"C:\SPB_Data"

POWERSHELL = os.path.join(
    os.environ.get("SystemRoot", r"C:\Windows"),
    "System32", "WindowsPowerShell", "v1.0", "powershell.exe",
)
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

# poller.state reasons written by ccbridge.il v2. Anything else is dropped.
STATE_REASONS = frozenset({
    "tick", "armed", "stopped", "claimed", "done", "claim-failed",
    "cleanup-pending", "stale-pending", "stale-discarded", "internal-error",
})

_PID_RE = re.compile(r"^\d{1,10}$")
_TOKEN_RE = re.compile(r"^[0-9]{1,20}-[0-9]{1,10}$")
_SEQ_RE = re.compile(r"^[0-9A-Za-z-]{1,40}$")
_INT_RE = re.compile(r"^\d{1,10}$")
_SESSION_RE = re.compile(r"^\d{1,20}$")
_TIME_RE = re.compile(r"^[A-Za-z0-9 :]{1,40}$")
_YESNO = frozenset({"yes", "no"})
_HOLDER_RE = re.compile(r"^pid=(\d{1,10}) since=(\d{1,12}) prog=([A-Za-z0-9._ -]{0,64})$")


class LiveDirRefused(RuntimeError):
    """CCBRIDGE_TEST=1 and a path under one of LIVE_ROOTS was passed in."""


class LockBusy(Exception):
    """client.lock is held by another client for longer than the wait budget."""

    def __init__(self, holder: str):
        super().__init__(holder)
        self.holder = holder


class LockUnavailable(Exception):
    """client.lock could not be opened at all (a directory, a deny ACL, ...)."""

    def __init__(self, path: str, error: OSError):
        super().__init__(f"{path}: {error}")
        self.path = path
        self.error = error


class WriteRefused(Exception):
    """atomic_write could not install the file within its budget."""

    def __init__(self, error: OSError, holders: list):
        super().__init__(str(error))
        self.error = error
        self.holders = holders


# --------------------------------------------------------- default IO directory

# A bare drive root does not count: a folder made there inherits write access
# for other accounts. ccBridgeDefaultDir in ccbridge.il applies the same rule.
_DRIVE_PATH_RE = re.compile(r"^[A-Za-z]:[\\/]+[^\\/]")


def _profile_root() -> str:
    """<USERPROFILE>\\.ccbridge, or "" when USERPROFILE does not name a folder on a drive.

    Judged from the variable alone, whether or not the folder exists: the test
    guard below must cover the live directory either way.
    """
    profile = os.environ.get("USERPROFILE", "")
    if not _DRIVE_PATH_RE.match(profile):
        return ""
    return os.path.normpath(os.path.join(profile, ".ccbridge"))


def _computer_name() -> str:
    """This machine's NetBIOS name, "" on failure.

    Asked from Windows rather than read from COMPUTERNAME: an MCP host may
    start the server with a reduced environment that lacks the variable.
    """
    try:
        buf = ctypes.create_unicode_buffer(256)
        size = ctypes.c_uint32(len(buf))
        if ctypes.WinDLL("kernel32").GetComputerNameW(buf, ctypes.byref(size)):
            return buf.value
    except (AttributeError, OSError):
        pass
    return ""


def default_iodir() -> str:
    """<USERPROFILE>/.ccbridge/<computer name>, the same path ccbridge.il builds.

    "" when either part is unusable: USERPROFILE must name a folder that exists,
    and not a drive root. Callers must treat "" as "no directory": joined with
    a file name it would mean the current directory. The computer name keeps a
    roaming profile from carrying one machine's enable marker to another.

    Ask before anything starts powershell.exe, which creates a missing profile
    folder by itself; allegro_eval asks once, at import.
    """
    root, name = _profile_root(), _computer_name()
    if not root or not name or not os.path.isdir(os.path.dirname(root)):
        return ""
    return os.path.join(root, name)


# --------------------------------------------------------------------- guard

# Fixed when the module is loaded, so a test that patches USERPROFILE cannot
# move the guard away from the real directory.
LIVE_ROOTS = tuple(root for root in (LIVE_ROOT, _profile_root()) if root)

_LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
_ADMIN_SHARE_RE = re.compile(r"^[A-Za-z]\$$")


def _this_machine_names() -> set[str]:
    names = set(_LOOPBACK_HOSTS)
    candidates = [os.environ.get("COMPUTERNAME", "")]
    try:
        candidates.append(socket.gethostname())
    except OSError:
        pass
    for name in candidates:
        if name:
            names.add(name.lower())
            names.add(name.split(".", 1)[0].lower())
    return names


def _local_form(path: str) -> str:
    """The drive-letter form of path when it is one of the aliases below.

    \\\\?\\X:\\..., \\\\.\\X:\\... -> X:\\...
    \\\\?\\UNC\\host\\share\\..., \\\\.\\UNC\\... -> \\\\host\\share\\...
    \\\\<this machine>\\x$\\... -> x:\\...   (localhost, 127.0.0.1, ::1, computername)
    Anything else comes back unchanged. Mapped drive letters are not resolved.
    """
    p = path.replace("/", "\\")
    low = p.lower()
    for prefix in ("\\\\?\\unc\\", "\\\\.\\unc\\"):
        if low.startswith(prefix):
            p = "\\\\" + p[len(prefix):]
            break
    else:
        for prefix in ("\\\\?\\", "\\\\.\\"):
            if low.startswith(prefix):
                p = p[len(prefix):]
                break
    if p.startswith("\\\\"):
        parts = p[2:].split("\\")
        if (len(parts) >= 2 and parts[0].lower() in _this_machine_names()
                and _ADMIN_SHARE_RE.match(parts[1])):
            p = parts[1][0] + ":\\" + "\\".join(parts[2:])
    return p


def _under_live_root(path: str) -> bool:
    p = os.path.normcase(_local_form(path))
    for live in LIVE_ROOTS:
        root = os.path.normcase(os.path.abspath(live))
        if p == root or p.startswith(root.rstrip("\\/") + os.sep):
            return True
    return False


def guard_path(path: str) -> None:
    """Under CCBRIDGE_TEST=1, refuse any path under LIVE_ROOTS.

    The path as given and its absolute form are checked first, so a test that
    passes a live path on purpose raises without any disk access; the realpath
    check then catches a junction or symlink that leads there. Each check also
    sees through the \\\\?\\ / \\\\.\\ prefixes and loopback admin-share UNC paths
    (see _local_form); a mapped drive letter pointing back at this machine is
    not covered.
    """
    if os.environ.get(TEST_ENV) != "1":
        return
    if _under_live_root(path) or _under_live_root(os.path.abspath(path)):
        raise LiveDirRefused(f"CCBRIDGE_TEST=1 refuses live path {path}")
    if _under_live_root(os.path.realpath(path)):
        raise LiveDirRefused(f"CCBRIDGE_TEST=1 refuses live path {path} (via realpath)")


def is_remote(path: str) -> bool:
    """True for UNC paths and mapped network drives.

    Holder lookups, local process checks and heartbeat ages mean nothing for
    a directory another machine serves, so callers say so instead of guessing.
    """
    p = os.path.abspath(path)
    if p.startswith("\\\\") or p.startswith("//"):
        return True
    drive = os.path.splitdrive(p)[0]
    if not drive:
        return False
    try:
        get_type = ctypes.WinDLL("kernel32").GetDriveTypeW
        get_type.argtypes = [ctypes.c_wchar_p]
        get_type.restype = ctypes.c_uint
        return get_type(drive + "\\") == 4          # DRIVE_REMOTE
    except (AttributeError, OSError):
        return False


def normalize_eol(text: str) -> str:
    """CR LF -> LF. SKILL's outfile writes CR LF on Windows."""
    return text.replace("\r\n", "\n")


def read_skill_text(path: str, cap: int, encoding: str = "utf-8") -> str | None:
    """Read up to cap bytes of a SKILL-written file as LF text; None if unreadable."""
    guard_path(path)
    try:
        with open(path, "rb") as fh:
            raw = fh.read(cap)
    except OSError:
        return None
    return normalize_eol(raw.decode(encoding, "replace"))


def _clean(text: str, cap: int) -> str:
    """Printable ASCII only, capped. For quoting unverified file content."""
    out = "".join(c if " " <= c <= "~" else "?" for c in text)
    return out[:cap]


# ---------------------------------------------------------------- client lock

_THREAD_LOCK = threading.Lock()


def _prog_name() -> str:
    base = os.path.basename(sys.argv[0]) if sys.argv and sys.argv[0] else "python"
    base = re.sub(r"[^A-Za-z0-9._ -]", "_", base)[:64]
    return base or "python"


def parse_holder(raw: bytes) -> str:
    """Render client.lock's holder text. It is only ever a recorded claim."""
    text = raw.decode("ascii", "replace").split("\n", 1)[0].strip()
    m = _HOLDER_RE.match(text)
    if not m:
        return "last recorded holder (unverified): unreadable"
    pid, since, prog = m.groups()
    try:
        when = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(int(since)))
    except (OverflowError, OSError, ValueError):
        when = since
    return f"last recorded holder (unverified): pid={pid} since {when} prog={prog}"


def _read_holder(fh) -> str:
    try:
        fh.seek(0)
        return parse_holder(fh.read(HOLDER_READ_CAP))
    except OSError:
        return "last recorded holder (unverified): unreadable"


@contextlib.contextmanager
def client_lock(iodir: str, wait_s: float):
    """Serialize clients of one IO directory.

    A threading.Lock covers callers in this process; msvcrt.locking on one
    byte at LOCK_OFFSET covers other processes, and the OS drops that lock
    when its process dies, so a crashed client never wedges the rest. The file
    is never deleted. Liveness is never probed with os.kill(pid, 0): on Windows
    that terminates the process.

    Raises LockBusy after wait_s, or LockUnavailable when the file cannot be
    opened at all.
    """
    guard_path(iodir)
    wait_s = max(0.0, float(wait_s))
    deadline = time.monotonic() + wait_s
    if not _THREAD_LOCK.acquire(timeout=wait_s):
        raise LockBusy("held by another thread of this process")
    try:
        path = os.path.join(iodir, LOCK_NAME)
        try:
            fh = open(path, "a+b")
        except OSError as exc:
            raise LockUnavailable(path, exc) from None
        try:
            while True:
                try:
                    fh.seek(LOCK_OFFSET)
                    msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError:
                    if time.monotonic() >= deadline:
                        raise LockBusy(_read_holder(fh)) from None
                    time.sleep(RETRY_STEP)
            try:
                try:
                    fh.seek(0)
                    fh.truncate()
                    fh.write(f"pid={os.getpid()} since={int(time.time())} "
                             f"prog={_prog_name()}\n".encode("ascii"))
                    fh.flush()
                except OSError:
                    pass          # the byte lock is what counts; the text is a courtesy
                yield path
            finally:
                try:
                    fh.seek(LOCK_OFFSET)
                    msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
                except OSError:
                    pass          # closing the handle releases it anyway
        finally:
            fh.close()
    finally:
        _THREAD_LOCK.release()


# ------------------------------------------------------------ write / remove

def atomic_write(iodir: str, final: str, text: str, tmp_name: str,
                 encoding: str = "utf-8", budget_s: float = 2.0) -> bytes:
    """Write <iodir>/<tmp_name>, then os.replace it onto <iodir>/<final>.

    Text is written with "\\n" line ends. PermissionError from os.replace (the
    target is held open without FILE_SHARE_DELETE) is retried every 50 ms for
    budget_s. On failure the tmp file is removed and WriteRefused carries the
    error and the holders of the target. Returns the exact bytes installed.
    """
    guard_path(iodir)
    final_path = os.path.join(iodir, final)
    tmp_path = os.path.join(iodir, tmp_name)
    data = text.replace("\r\n", "\n").encode(encoding)
    with open(tmp_path, "wb") as fh:
        fh.write(data)
    deadline = time.monotonic() + budget_s
    while True:
        try:
            os.replace(tmp_path, final_path)
            return data
        except PermissionError as exc:
            err = exc
            if time.monotonic() >= deadline:
                break
            time.sleep(RETRY_STEP)
        except OSError as exc:
            err = exc
            break
    try:
        os.remove(tmp_path)
    except OSError:
        pass
    raise WriteRefused(err, holders(final_path))


def remove_with_retry(path: str, budget_s: float = 2.0) -> tuple[str, str]:
    """Delete path. Returns ("removed"|"absent"|"held", error text)."""
    guard_path(path)
    deadline = time.monotonic() + budget_s
    while True:
        try:
            os.remove(path)
            return "removed", ""
        except FileNotFoundError:
            return "absent", ""
        except PermissionError as exc:
            if time.monotonic() >= deadline:
                return "held", str(exc)
            time.sleep(RETRY_STEP)
        except OSError as exc:
            return "held", str(exc)


def sweep_tmp(iodir: str, prefix: str, max_age_s: float = 60.0) -> int:
    """Remove <prefix>*.tmp files older than max_age_s. Call under client_lock."""
    guard_path(iodir)
    pattern = re.compile(r"^" + re.escape(prefix) + r"[0-9A-Za-z-]{1,80}\.tmp$")
    removed = 0
    try:
        names = os.listdir(iodir)
    except OSError:
        return 0
    now = time.time()
    for name in names:
        if not pattern.match(name):
            continue
        path = os.path.join(iodir, name)
        try:
            if now - os.path.getmtime(path) > max_age_s:
                os.remove(path)
                removed += 1
        except OSError:
            pass
    return removed


# ------------------------------------------------------------ Restart Manager
#
# Read-only use only: start a session, register one file, list the processes
# that hold it, end the session. Nothing else in rstrtmgr.dll is ever bound,
# and the session is always ended in a finally.

_ERROR_SUCCESS = 0
_ERROR_MORE_DATA = 234
_CCH_RM_SESSION_KEY = 32
_CCH_RM_MAX_APP_NAME = 255
_CCH_RM_MAX_SVC_NAME = 63
_RM_MAX_LIST = 64
_RM_GETLIST_TRIES = 3


class _FILETIME(ctypes.Structure):
    _fields_ = [("dwLowDateTime", ctypes.c_uint32),
                ("dwHighDateTime", ctypes.c_uint32)]


class _RM_UNIQUE_PROCESS(ctypes.Structure):
    _fields_ = [("dwProcessId", ctypes.c_uint32),
                ("ProcessStartTime", _FILETIME)]


class _RM_PROCESS_INFO(ctypes.Structure):
    _fields_ = [("Process", _RM_UNIQUE_PROCESS),
                ("strAppName", ctypes.c_wchar * (_CCH_RM_MAX_APP_NAME + 1)),
                ("strServiceShortName", ctypes.c_wchar * (_CCH_RM_MAX_SVC_NAME + 1)),
                ("ApplicationType", ctypes.c_int),
                ("AppStatus", ctypes.c_uint32),
                ("TSSessionId", ctypes.c_uint32),
                ("bRestartable", ctypes.c_int)]


# Sizes from restartmanager.h; a mismatch means the declaration is wrong and
# RmGetList would write past the buffer, so holders() refuses to run.
RM_UNIQUE_PROCESS_SIZE = 12
RM_PROCESS_INFO_SIZE = 668


def _system32() -> str:
    """The real System32 directory, from the API rather than the environment."""
    try:
        buf = ctypes.create_unicode_buffer(260)
        n = ctypes.WinDLL("kernel32").GetSystemDirectoryW(buf, 260)
        if 0 < n < 260:
            return buf.value
    except (AttributeError, OSError):
        pass
    return os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32")


_RM = None


def _rm():
    global _RM
    if _RM is None:
        dll = ctypes.WinDLL(os.path.join(_system32(), "rstrtmgr.dll"))
        start = dll.RmStartSession
        start.argtypes = [ctypes.POINTER(ctypes.c_uint32), ctypes.c_uint32, ctypes.c_wchar_p]
        start.restype = ctypes.c_uint32
        register = dll.RmRegisterResources
        register.argtypes = [ctypes.c_uint32, ctypes.c_uint, ctypes.POINTER(ctypes.c_wchar_p),
                             ctypes.c_uint, ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p]
        register.restype = ctypes.c_uint32
        get_list = dll.RmGetList
        get_list.argtypes = [ctypes.c_uint32, ctypes.POINTER(ctypes.c_uint),
                             ctypes.POINTER(ctypes.c_uint), ctypes.c_void_p,
                             ctypes.POINTER(ctypes.c_uint32)]
        get_list.restype = ctypes.c_uint32
        end = dll.RmEndSession
        end.argtypes = [ctypes.c_uint32]
        end.restype = ctypes.c_uint32
        _RM = (start, register, get_list, end)
    return _RM


def holders(path: str) -> list[tuple[int, str]]:
    """Processes holding path, as [(pid, app name)].

    [] means "holder unknown", never "nobody holds it": UNC and mapped network
    paths are not queried, any API error yields [], and kernel-mode holders
    such as an anti-virus minifilter are not listed by the Restart Manager.
    """
    guard_path(path)
    if (ctypes.sizeof(_RM_UNIQUE_PROCESS) != RM_UNIQUE_PROCESS_SIZE
            or ctypes.sizeof(_RM_PROCESS_INFO) != RM_PROCESS_INFO_SIZE):
        return []
    full = os.path.abspath(path)
    if is_remote(full):
        return []
    try:
        start, register, get_list, end = _rm()
    except (OSError, AttributeError):
        return []
    handle = ctypes.c_uint32(0)
    key = ctypes.create_unicode_buffer(_CCH_RM_SESSION_KEY + 1)
    try:
        if start(ctypes.byref(handle), 0, key) != _ERROR_SUCCESS:
            return []
    except OSError:
        return []
    try:
        files = (ctypes.c_wchar_p * 1)(full)
        if register(handle.value, 1, files, 0, None, 0, None) != _ERROR_SUCCESS:
            return []
        needed = ctypes.c_uint(0)
        count = ctypes.c_uint(0)
        reasons = ctypes.c_uint32(0)
        rc = get_list(handle.value, ctypes.byref(needed), ctypes.byref(count),
                      None, ctypes.byref(reasons))
        if rc == _ERROR_SUCCESS:
            return []
        infos = None
        tries = 0
        while rc == _ERROR_MORE_DATA and tries < _RM_GETLIST_TRIES:
            tries += 1
            size = min(max(needed.value, 1), _RM_MAX_LIST)
            infos = (_RM_PROCESS_INFO * size)()
            count = ctypes.c_uint(size)
            rc = get_list(handle.value, ctypes.byref(needed), ctypes.byref(count),
                          infos, ctypes.byref(reasons))
        if rc != _ERROR_SUCCESS or infos is None:
            return []
        out = []
        for info in infos[:min(count.value, len(infos))]:
            out.append((int(info.Process.dwProcessId),
                        _clean(info.strAppName, 64) or "?"))
        return out
    except OSError:
        return []
    finally:
        try:
            end(handle.value)
        except OSError:
            pass


def format_holders(found: list) -> str:
    if not found:
        return "holder unknown"
    return ", ".join(f"{name} (pid {pid})" for pid, name in found)


# ------------------------------------------------------------ poller.state

def _validate_state(key: str, value: str):
    """Return the parsed value, or None to drop the key."""
    if key == "bridge":
        return value if _INT_RE.match(value) else None
    if key == "session":
        return value if _SESSION_RE.match(value) else None
    if key == "reason":
        return value if value in STATE_REASONS else None
    if key == "time":
        return value if _TIME_RE.match(value) else None
    if key in ("armed", "busy", "stale_pending"):
        return value if value in _YESNO else None
    if key in ("tick", "busy_ticks", "busy_since", "posted_ticks",
               "claim_fails", "graves"):
        return int(value) if _INT_RE.match(value) else None
    if key == "last_claim":
        return value if (value == "" or _TOKEN_RE.match(value)) else None
    if key == "last_seq":
        return value if (value == "" or _SEQ_RE.match(value)) else None
    if key == "last_error":
        return _clean(value, 300)
    return None


def _parse_state(text: str, banner: str) -> dict | None:
    lines = text.split("\n")
    while lines and not lines[-1].strip():
        lines.pop()
    if len(lines) < 2 or lines[0].strip() != banner or lines[-1].strip() != "end: ok":
        return None
    out = {}
    for line in lines[1:-1]:
        key, sep, value = line.partition(":")
        if not sep:
            continue
        key = key.strip()
        parsed = _validate_state(key, value.strip())
        if parsed is not None:
            out[key] = parsed
    return out


def read_state(path: str, banner: str) -> dict | None:
    """Parse a poller.state file, or None when absent, torn or not ours.

    The first line must be the banner and the last "end: ok"; one retry after
    0.1 s covers a write in progress. Every known key is validated against a
    fixed pattern and dropped when it does not match; unknown keys are
    ignored. Adds mtime and age_s (seconds since the last write, by this
    machine's clock).
    """
    guard_path(path)
    for attempt in range(2):
        text = read_skill_text(path, STATE_READ_CAP, "ascii")
        if text is None:
            return None
        try:
            mtime = os.path.getmtime(path)
        except OSError:
            return None
        parsed = _parse_state(text, banner)
        if parsed is not None:
            parsed["mtime"] = mtime
            parsed["age_s"] = time.time() - mtime
            return parsed
        if attempt == 0:
            time.sleep(0.1)
    return None


def read_owner(iodir: str) -> dict | None:
    """{token, holders} of owner.lock, or None when there is no such file.

    The Allegro that owns the directory keeps the file open, so the holders
    are the evidence; the token is only what the file says, "" unless it is
    exactly <digits>-<digits>. The file is closed again at once: an Allegro
    that is starting must be able to delete one left behind.
    """
    if not iodir:
        return None
    path = os.path.join(iodir, OWNER_LOCK)
    guard_path(path)
    if not os.path.lexists(path):
        return None
    text = (read_skill_text(path, OWNER_READ_CAP, "ascii") or "").removesuffix("\n")
    return {"token": text if _TOKEN_RE.fullmatch(text) else "", "holders": holders(path)}


# ------------------------------------------------------------ processes

def running_allegro() -> list[dict] | None:
    """Every local allegro.exe as {pid, path, start_epoch}; None if the query failed.

    Same invocation pattern as the rest of the bridge: absolute powershell.exe,
    stdin DEVNULL (the MCP server's stdin carries JSON-RPC), no window, 20 s.
    start_epoch is None when Windows would not say (another user's process).
    """
    script = (
        "Get-Process -Name allegro -ErrorAction SilentlyContinue | ForEach-Object { "
        "$s = ''; try { $s = [string]([DateTimeOffset]$_.StartTime).ToUnixTimeSeconds() } catch {}; "
        "'{0}|{1}|{2}' -f $_.Id, $_.Path, $s }"
    )
    exe = POWERSHELL if os.path.isfile(POWERSHELL) else "powershell"
    try:
        out = subprocess.run(
            [exe, "-NoProfile", "-NonInteractive", "-Command", script],
            stdin=subprocess.DEVNULL, capture_output=True, text=True,
            timeout=20, creationflags=NO_WINDOW,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    procs = []
    for line in (out or "").splitlines():
        parts = line.strip().split("|")
        if len(parts) != 3 or not _PID_RE.match(parts[0]):
            continue
        start = int(parts[2]) if re.match(r"^\d{1,12}$", parts[2]) else None
        procs.append({"pid": int(parts[0]), "path": parts[1][:400], "start_epoch": start})
    return procs


# ------------------------------------------------------------ client.state.json

MALFORMED_STATE_JSON = "ignored malformed client.state.json"
V1_STOP_FUTURE_SLACK = 86400.0


def _valid_time(when) -> float | None:
    """A finite epoch t with 0 < t <= now + 1 day, as float; None otherwise.

    Integers are range-checked before float() so a huge one cannot overflow;
    NaN and Infinity (json.loads accepts both) fail isfinite.
    """
    if isinstance(when, bool) or not isinstance(when, (int, float)):
        return None
    limit = time.time() + V1_STOP_FUTURE_SLACK
    if isinstance(when, int):
        return float(when) if 0 < when <= limit else None
    if not math.isfinite(when) or not 0 < when <= limit:
        return None
    return float(when)


def _valid_v1_stop(note) -> dict | None:
    if not isinstance(note, dict):
        return None
    channel = note.get("channel")
    seq = note.get("seq")
    when = _valid_time(note.get("time"))
    leftover = note.get("leftover")
    held = note.get("holders", [])
    if channel not in ("rw", "ro") or not isinstance(seq, str) or not _SEQ_RE.match(seq):
        return None
    if when is None:
        return None
    if leftover not in ("removed", "held", "absent"):
        return None
    clean = []
    if isinstance(held, list):
        for item in held[:16]:
            if (isinstance(item, list) and len(item) == 2 and isinstance(item[0], int)
                    and not isinstance(item[0], bool) and isinstance(item[1], str)):
                clean.append([item[0], _clean(item[1], 64)])
    return {"channel": channel, "seq": seq, "time": when,
            "holders": clean, "leftover": leftover}


def load_client_state(iodir: str) -> dict:
    """client.state.json, validated. {} when absent or unreadable.

    A v1_stop note whose time is not a finite number in (0, now + 1 day] is
    treated as absent, and the result carries a one-line "warning" instead.
    Nothing here raises for bad content. No directory ("") means no state.
    """
    if not iodir:
        return {}
    guard_path(iodir)
    try:
        with open(os.path.join(iodir, STATE_JSON), "rb") as fh:
            raw = fh.read(STATE_JSON_CAP + 1)
    except OSError:
        return {}
    if len(raw) > STATE_JSON_CAP:
        return {}
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError):
        return {}
    if not isinstance(data, dict):
        return {}
    out = {}
    raw_note = data.get("v1_stop")
    note = _valid_v1_stop(raw_note)
    if note:
        out["v1_stop"] = note
    elif isinstance(raw_note, dict) and "time" in raw_note \
            and _valid_time(raw_note.get("time")) is None:
        out["warning"] = (f"{MALFORMED_STATE_JSON}: v1_stop.time is not a finite "
                          "number in (0, now + 1 day]; the v1-stop note was not used.")
    return out


def save_client_state(iodir: str, data: dict) -> None:
    """Write client.state.json. Only the v1_stop note is stored."""
    keep = {k: v for k, v in data.items() if k == "v1_stop"}
    atomic_write(iodir, STATE_JSON, json.dumps(keep, sort_keys=True),
                 f"client.state-{os.getpid()}.tmp", budget_s=0.5)
