"""Evaluate SKILL code inside a running Allegro PCB Editor / APD session.

Transport, protocol v2 (see skill/ccbridge.il for the Allegro side and
docs/bridge-v2.md for the whole protocol). <iodir> is private to one user on
one machine unless --iodir says otherwise: <USERPROFILE>/.ccbridge/<computer
name>, built the same way by ccbridge.il. Whoever can write it can run SKILL in
that user's Allegro. When several Allegro load ccbridge.il, exactly one owns
<iodir> (it holds owner.lock open) and runs requests.
    1. gate      req_check on the wrapped code, before any disk access
    2. lock      <iodir>/client.lock, so clients never interleave
    3. install   <iodir>/req-<pid>-<seq>.tmp, then os.replace onto req.il
    4. trigger   allegro_sendcmd.exe, stdin = "skill ccBridgeExec()" (best effort)
    5. wait for  <iodir>/resp.done holding exactly our seq, then read resp.txt
                 (framed, must carry our seq and ---END---)
    6. timeout   withdraw our own req.il, linger 2 s for a late reply, and report
                 NOT SENT / NOT RUN / CLAIMED, NO REPLY / UNKNOWN plus a diagnosis
                 built only from facts on disk and in poller.state

On the Allegro side a v2 poller claims req.il by renaming it to
run-<session>-<n>.il before load(), so a request runs at most once and a file
that cannot be deleted afterwards can never run again. A v1 poller loads req.il
in place; the client detects when v1 stops itself and says so.

This file-plus-sendcmd path replaces an earlier ipcSkillProcess / fd-3 / fd-4
attempt. Not because those names are missing -- probing a live 23.1 session on
2026-08-21 found all 16 ipc* bound -- and not for lack of documentation
either: the DFII IPC SKILL
reference ships with the 17.4 install, and qtform (docs/qtform.md) uses
ipcBeginProcess on 17.4. The reason is direction: ipc* spawns a child process
from Allegro, where a bridge has to reach inward.

Step 4 is best effort, not the contract. allegro_sendcmd.exe picks a window by
title and exits 0 whether or not Allegro ever acts on the message -- observed
2026-09-07 dropping every command, including plain console commands needing no
SKILL, while the same commands typed by hand ran fine. What actually guarantees
delivery is ccbridge.il's 700 ms poller, which picks req.il up regardless. Arm
it (see the "enable" marker in ccbridge.il) and a dead sendcmd costs latency
instead of the whole bridge. "No Allegro found" therefore no longer aborts a
request; it becomes a line in the timeout diagnosis.

Step 1 is gated by req_check: a SKILL error of the `(if(...))` kind can escape
the SKILL side's errset. Since v2 the wrapper itself also puts an errset
around the caller's code, so an ordinary runtime error no longer unwinds out
of load() -- the unwind that left req.il held open and made ccbridge.il v1 stop
its poller (measured headless on 17.4, 2026-09-19). A rejected request is
never written or sent, and a rejection touches nothing in the IO directory.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import itertools
import math
import os
import re
import secrets
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field

import bridge_io
import cadence
import req_check

POWERSHELL = bridge_io.POWERSHELL
NO_WINDOW = bridge_io.NO_WINDOW

# "" when there is none; never join a name onto that. Decided here, once: later on
# powershell.exe may have created a profile folder that was missing.
IO_DIR = bridge_io.default_iodir()
OLD_IO_DIR = r"C:\SPB_Data\ccbridge"   # the default before 2026-12-23, for one diagnosis line
SEQ_FILE = "seq.counter"
REQ = "req.il"
RESP = "resp.txt"
DONE = "resp.done"
ENABLE = "enable"
STATE = "poller.state"
STATE_BANNER = "CCBRIDGE-STATE/1"
LOCK = bridge_io.LOCK_NAME
OUT_TMP = "out.tmp"   # v1 ccBridgeExec's output redirect; v2 never creates it

PING = 'list("pong" axlGetVariable("computername"))'

# Whether a poller is running has to come from the session. The enable marker
# is read once, when ccbridge.il loads, so it cannot answer that question: a
# marker created afterwards has armed nothing, auto-arming can fail, and
# ccbridgeunwatch stops the timer without touching the marker. The last two
# elements are the ccbridge.il version ("1" when the file predates v2) and the
# number of claimed files waiting to be deleted.
STATUS_PROBE = (
    'list("pong" axlGetDrawingName()'
    " if(boundp('ccBridgeTimerId)"
    ' if(ccBridgeTimerId "poller armed" "poller NOT armed")'
    ' "ccbridge.il not loaded")'
    " if(boundp('ccBridgeVersion) ccBridgeVersion \"1\")"
    " if(boundp('ccBridgeGraves) length(ccBridgeGraves) 0))"
)

# Console-context trigger. See evaluate() for why this one is the default.
CONSOLE_TRIGGER = "skill ccBridgeExec()"
REGISTERED_TRIGGER = "ccbridge"

POLL_INTERVAL = 0.7        # ccBridgeWatch's axlUIWTimerAdd period, in seconds
POLL_GRACE = 2.0           # below this a timeout proves nothing about the poller
FRESH_S = 45.0             # poller.state heartbeat counts as fresh up to this age
SESSION_SLACK_S = 5.0      # session id vs allegro.exe start time
LOCK_WAIT_MIN = 5.0        # client.lock wait is max(timeout, this)
LOCK_WAIT_MAX = 3600.0
TIMEOUT_MAX = 86400.0      # evaluate() refuses anything outside (0, this] or non-finite
REMOVE_BUDGET = 2.0        # orphan / withdraw delete retries
WITHDRAW_LINGER = 2.0      # wait for a late matching reply after withdrawing
TMP_MAX_AGE = 60.0
RESP_READ_CAP = 32 * 1024 * 1024
RUN_SCAN_CAP = 1000

SEQ_RE = re.compile(r"^\d{1,12}-[0-9a-f]{8}$")
_RUN_RE = re.compile(r"^run-(\d{1,20}-\d{1,10})\.il$")
_COUNTER_RE = re.compile(r"^\d{1,12}$")

SENTINEL = "ccBridgeReqError"
SENTINEL_RESULT = "see OUTPUT section"

NO_IO_DIR = (
    "no IO directory: the default is <USERPROFILE>/.ccbridge/<computer name>, and "
    "USERPROFILE must name a folder that already exists when this program starts, on a "
    "drive letter and not the drive root itself. Correct the environment and start this "
    "program again, or name a directory with --iodir "
    "where the command has that option."
)

V1_STOP_WARNING = (
    "Allegro could not delete req.il after this request (held by: {holders}). "
    "ccbridge.il v1 stops its poller when that happens ('req.il could not be "
    "deleted -- polling stopped'), so later requests time out unless sendcmd "
    "delivers or someone types ccbridgewatch in Allegro. Leftover req.il: "
    "{leftover}. ccbridge.il v2 does not stop."
)


class BridgeError(RuntimeError):
    pass


# ------------------------------------------------------------------ plumbing

def find_sendcmd(explicit: str | None = None) -> str:
    """Locate allegro_sendcmd.exe, preferring the release that is actually running."""
    if explicit:
        if not os.path.isfile(explicit):
            raise BridgeError(f"--sendcmd not found: {explicit}")
        return explicit

    for path in running_allegro_dirs():
        candidate = os.path.join(path, "allegro_sendcmd.exe")
        if os.path.isfile(candidate):
            return candidate

    exe = cadence.find(cadence.SENDCMD)
    if not exe:
        raise BridgeError(
            f"allegro_sendcmd.exe not found under {cadence.BASE}\\*\\{cadence.SENDCMD} "
            "-- set CDSROOT if Cadence is installed elsewhere"
        )
    return exe


def running_allegro_dirs() -> list[str]:
    """Return tools/bin directories of currently running allegro.exe processes.

    A wrapper over bridge_io.running_allegro(), which uses an absolute
    powershell.exe path and a detached stdin so that this stays safe when
    called from the MCP server, whose stdin carries JSON-RPC traffic.
    """
    dirs = []
    for proc in bridge_io.running_allegro() or []:
        path = proc.get("path") or ""
        if path.lower().endswith("allegro.exe"):
            d = os.path.dirname(path)
            if d not in dirs:
                dirs.append(d)
    return dirs


def read_counter(iodir: str) -> int:
    try:
        with open(os.path.join(iodir, SEQ_FILE), "rb") as fh:
            text = fh.read(32).decode("ascii", "replace").strip()
    except OSError:
        return 0
    return int(text) if _COUNTER_RE.match(text) else 0


def write_counter(iodir: str, value: int) -> str:
    """Store seq.counter; returns an error text, "" on success."""
    try:
        bridge_io.atomic_write(iodir, SEQ_FILE, str(value),
                               f"seq-{os.getpid()}.tmp", budget_s=0.5)
    except bridge_io.WriteRefused as exc:
        return str(exc.error)
    except OSError as exc:
        return str(exc)
    return ""


DESIGN_MAX = 260
DESIGN_TAG = "ccBridgeDesignMismatch"


def check_design(design: str) -> str:
    """The design as it goes into the request, or BridgeError when it is unusable.

    It ends up inside a SKILL string literal, so only printable ASCII without
    a double quote is taken, and every backslash becomes a slash, which is
    also how axlGetDrawingName() reports paths.
    """
    if (not isinstance(design, str) or not 0 < len(design) <= DESIGN_MAX
            or design != design.strip() or '"' in design
            or not all(" " <= c <= "~" for c in design)):
        raise BridgeError(
            "NOT SENT: design must be the file name or full path of a design: 1 to "
            f"{DESIGN_MAX} printable ASCII characters, no double quote, no blank at "
            "either end. Nothing was written.")
    return design.replace("\\", "/")


def _open_ends(code: str) -> list[str]:
    """Why the code is not complete by itself; [] when it is.

    Brackets that balance only together with the wrapper would close the branch
    the design check guards, and what follows would run on any design.
    """
    problems = req_check._blank_strings_and_comments(code)[1]
    toks = req_check._tokenize(code)
    match, stray = req_check._match_brackets(toks)
    if not problems and (stray or len(toks) in match.values()):
        problems = ["unmatched bracket"]
    return problems


def wrap(code: str, seq: str, legacy: bool = False, design: str | None = None) -> str:
    """Wrap user SKILL code so its value lands in the ccBridgeRaw global.

    Line 1 sets ccBridgeSeq and the caller's code starts on line 3, so an
    error at request-file line N is the caller's line N-2. The v2 form puts an
    errset inside the request: a runtime error is printed to the capture and
    the value becomes the sentinel ccBridgeReqError, so load() always reaches
    the end of the file. legacy=True gives the pre-v2 form, byte for byte.

    With design (as check_design returned it) line 2 also compares the open
    design, and the caller's code is evaluated only when it matches. Otherwise
    the value is a list of a tag holding this seq and the open design. The
    drawing name is not converted on the SKILL side: a backslash byte in it can
    be half of a cp950 character, and a mismatch is the safe answer.
    """
    body = code.rstrip()
    if legacy:
        return f'ccBridgeSeq = "{seq}"\nccBridgeRaw = progn(\n{body}\n)\n'
    if design is not None:
        opened = "axlGetDrawingName()"
        want = design.lower()
        if "/" not in want:
            opened, want = f'rindex({opened} "/")', "/" + want
        return (f'ccBridgeSeq = "{seq}"\n'
                f'or( errset( setq( ccBridgeRaw if( equal(lowerCase(or({opened} "")) "{want}") '
                "progn(\n"
                f"{body}\n"
                f') list("{DESIGN_TAG} {seq}" axlGetDrawingName()))) t) '
                "setq( ccBridgeRaw 'ccBridgeReqError))\n")
    return (f'ccBridgeSeq = "{seq}"\n'
            "or( errset( setq( ccBridgeRaw progn(\n"
            f"{body}\n"
            ")) t) setq( ccBridgeRaw 'ccBridgeReqError))\n")


def parse_response(text: str) -> dict:
    """Split a resp.txt into its fields. SKILL writes CR LF; it is read as LF."""
    text = bridge_io.normalize_eol(text)
    header, _, body = text.partition("---OUTPUT---\n")
    output, _, tail = body.partition("\n---RESULT---\n")
    result, _, _ = tail.partition("---END---")
    meta = {}
    for line in header.splitlines():
        key, sep, value = line.partition(":")
        if sep:
            meta[key.strip()] = value.strip()
    return {
        "seq": meta.get("seq", ""),
        "status": meta.get("status", ""),
        "output": output,
        "result": result.strip(),
        "bridge": meta.get("bridge", ""),
        "claim": meta.get("claim", ""),
        "capture": meta.get("capture", ""),
        "complete": "---END---" in text,
    }


def map_sentinel(parsed: dict) -> dict:
    """ok + ccBridgeReqError means the caller's code raised inside the wrapper."""
    if parsed.get("status") == "ok" and parsed.get("result") == SENTINEL:
        parsed["status"] = "error"
        parsed["result"] = SENTINEL_RESULT
    return parsed


def clear(iodir: str) -> list[str]:
    """Remove resp.txt, resp.done and req.il; return the names that stayed."""
    stuck = []
    if not iodir:
        return stuck
    for name in (RESP, DONE, REQ):
        try:
            os.remove(os.path.join(iodir, name))
        except FileNotFoundError:
            pass
        except OSError:
            stuck.append(name)
    return stuck


def _v1_out_tmp(iodir: str, since: float | None) -> tuple[bool, bool]:
    """(in_flight, stale) for v1's out.tmp; v2 never creates that file.

    A crashed session can leave out.tmp behind, so one older than the request
    is reported as stale rather than as work in progress.
    """
    out_path = os.path.join(iodir, OUT_TMP)
    if not os.path.isfile(out_path):
        return False, False
    if since is None:
        return True, False
    try:
        fresh = os.path.getmtime(out_path) >= since - 1.0
    except OSError:
        fresh = False
    return fresh, not fresh


def transport_state(iodir: str = IO_DIR, since: float | None = None) -> dict:
    """Disk facts about the channel (kept for allegro_status and old callers)."""
    in_flight, stale = _v1_out_tmp(iodir, since) if iodir else (False, False)
    return {
        "req_pending": bool(iodir) and os.path.isfile(os.path.join(iodir, REQ)),
        "enable_marker": bool(iodir) and os.path.isfile(os.path.join(iodir, ENABLE)),
        "allegro_running": bool(running_allegro_dirs()),
        "in_flight": in_flight,
        "stale_out_tmp": stale,
    }


def _digest_of(path: str):
    """sha256 hex of the file, None when absent, "" when unreadable."""
    try:
        with open(path, "rb") as fh:
            return hashlib.sha256(fh.read()).hexdigest()
    except FileNotFoundError:
        return None
    except OSError:
        return ""


# ------------------------------------------------------------------ responses

def _take_response(iodir: str, seq: str, memo: dict) -> dict | None:
    """The response for exactly `seq`, or None.

    resp.done must hold our full seq on a complete line (Allegro writes it
    last), resp.txt must end with ---END--- and carry the same seq. A done
    marker for another seq is removed; if that fails it is ignored until it
    changes, and nothing is raised.
    """
    done = os.path.join(iodir, DONE)
    text = bridge_io.read_skill_text(done, 256, "ascii")
    if text is None:
        return None
    if not text.endswith("\n"):
        return None                     # still being written, or not a marker
    if text.strip() != seq:
        try:
            st = os.stat(done)
            fingerprint = (st.st_mtime_ns, st.st_size)
        except OSError:
            return None
        if memo.get("ignored") != fingerprint:
            try:
                os.remove(done)
            except OSError:
                memo["ignored"] = fingerprint
        return None
    body = bridge_io.read_skill_text(os.path.join(iodir, RESP), RESP_READ_CAP)
    if body is None:
        return None
    parsed = parse_response(body)
    if not parsed["complete"] or parsed["seq"] != seq:
        return None
    return parsed


def _wait_response(iodir: str, seq: str, deadline: float) -> dict | None:
    memo: dict = {}
    while True:
        parsed = _take_response(iodir, seq, memo)
        if parsed is not None:
            return parsed
        if time.monotonic() >= deadline:
            return None
        time.sleep(0.05)


# ------------------------------------------------------------------ withdraw

@dataclass
class Verdict:
    kind: str                 # NOT RUN | CLAIMED, NO REPLY | UNKNOWN
    text: str                 # the verdict line, starting with "<kind>:"
    claim: str = ""
    response: dict | None = field(default=None)


def _claim_scan(iodir: str, seq: str, why: str) -> Verdict:
    line = f'ccBridgeSeq = "{seq}"'
    try:
        names = sorted(n for n in os.listdir(iodir) if _RUN_RE.match(n))[:RUN_SCAN_CAP]
    except OSError:
        names = []
    for name in names:
        head = bridge_io.read_skill_text(os.path.join(iodir, name), 200, "ascii")
        if head is None:
            continue
        first = head.split("\n", 1)[0]
        if first == line:
            tok = _RUN_RE.match(name).group(1)
            out = "run-%s.out present" % tok if os.path.isfile(
                os.path.join(iodir, f"run-{tok}.out")) else "no run-%s.out" % tok
            return Verdict(
                "CLAIMED, NO REPLY",
                f"CLAIMED, NO REPLY: Allegro claimed seq {seq} as {name} "
                f"({name} is still on disk, {out}); it is still executing, or it "
                "ran and its reply could not be written. Do not resend a write "
                "request until allegro_status shows the bridge idle.",
                claim=tok)
    state = bridge_io.read_state(os.path.join(iodir, STATE), STATE_BANNER)
    if state and state.get("last_seq") == seq:
        tok = state.get("last_claim", "")
        return Verdict(
            "CLAIMED, NO REPLY",
            f"CLAIMED, NO REPLY: poller.state (unverified) records seq {seq} as "
            f"its last claim ({'run-' + tok if tok else 'token not recorded'}); "
            "it is still executing, or it ran and its reply could not be written. "
            "Do not resend a write request until allegro_status shows the bridge idle.",
            claim=tok)
    return Verdict(
        "UNKNOWN",
        f"UNKNOWN: {why} and no claim for seq {seq} is visible: another client "
        "removed it, or it ran and later requests overwrote the evidence.")


def withdraw(iodir: str, seq: str, digest: str,
             linger: float = WITHDRAW_LINGER, since: float | None = None) -> Verdict:
    """Take our request back and say what became of it.

    req.il is ours only if its bytes hash to what we installed; a same-numbered
    file from another client is never touched. A reply for our seq that shows
    up while lingering wins over every verdict.

    `since` is when the request was written. v1 SKILL loads req.il in place and
    opens out.tmp before load(), so a fresh out.tmp means v1 may already have
    run the request even though req.il is still there (load() has returned but
    deleteFile/respond have not yet run). In that case removing req.il proves
    nothing, and NOT RUN would invite a duplicate write.
    """
    req = os.path.join(iodir, REQ)
    verdict = None
    mine = _digest_of(req)
    if mine == digest and _v1_out_tmp(iodir, since)[0]:
        verdict = Verdict(
            "CLAIMED, NO REPLY",
            f"CLAIMED, NO REPLY: ccbridge.il v1 is executing, or has just run, request "
            f"seq {seq} ({OUT_TMP} is open and newer than the request); req.il was left "
            "for v1 to remove. Do not resend a write request until allegro_status shows "
            "the bridge idle.")
    elif mine == digest:
        status, err = bridge_io.remove_with_retry(req, REMOVE_BUDGET)
        if status == "removed" and _v1_out_tmp(iodir, since)[0]:
            verdict = Verdict(
                "UNKNOWN",
                f"UNKNOWN: request seq {seq} was removed, but ccbridge.il v1 started a "
                f"request at the same moment ({OUT_TMP} is newer than the request), so it "
                "may have run.")
        elif status == "removed":
            verdict = Verdict(
                "NOT RUN",
                f"NOT RUN: request seq {seq} was withdrawn before any poller "
                "claimed it; it did not run and will not run.")
        elif status == "held":
            found = bridge_io.holders(req)
            verdict = Verdict(
                "UNKNOWN",
                f"UNKNOWN: request seq {seq} is still req.il but could not be "
                f"withdrawn ({err}); held by: {bridge_io.format_holders(found)}. "
                "It may still run once the holder lets go.")
        else:
            verdict = _claim_scan(iodir, seq, "req.il disappeared while being withdrawn")
    elif mine == "":
        verdict = Verdict(
            "UNKNOWN",
            f"UNKNOWN: req.il exists but could not be read, so it cannot be told "
            f"whether it is still request seq {seq}; it was left in place.")
    elif mine is None:
        verdict = _claim_scan(iodir, seq, "req.il disappeared")
    else:
        verdict = _claim_scan(iodir, seq, "req.il now holds a different request")

    end = time.monotonic() + max(0.0, linger)
    memo: dict = {}
    while True:
        parsed = _take_response(iodir, seq, memo)
        if parsed is not None:
            verdict.response = parsed
            break
        if time.monotonic() >= end:
            break
        time.sleep(0.05)
    return verdict


# In-flight requests, so a shutting-down MCP server can withdraw them.
_INFLIGHT: dict[int, tuple[str, str, str, float | None]] = {}
_INFLIGHT_LOCK = threading.Lock()
_INFLIGHT_KEYS = itertools.count(1)


def _register(iodir: str, seq: str, digest: str, since: float | None = None) -> int:
    with _INFLIGHT_LOCK:
        key = next(_INFLIGHT_KEYS)
        _INFLIGHT[key] = (iodir, seq, digest, since)
        return key


def _unregister(key: int) -> None:
    with _INFLIGHT_LOCK:
        _INFLIGHT.pop(key, None)


def abandon_inflight() -> list[Verdict]:
    """Best-effort withdraw of every request still in flight; no linger."""
    with _INFLIGHT_LOCK:
        items = list(_INFLIGHT.values())
        _INFLIGHT.clear()
    out = []
    for iodir, seq, digest, since in items:
        try:
            out.append(withdraw(iodir, seq, digest, linger=0.0, since=since))
        except Exception:                                   # noqa: BLE001
            pass
    return out


# ------------------------------------------------------------------ v1 stop

def _v1_stop_text(note: dict) -> str:
    # load_client_state already range-checks the time; this only keeps a
    # future caller with an unchecked note from raising here.
    try:
        when = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(note["time"]))
    except (OverflowError, OSError, ValueError, TypeError):
        when = "an unreadable time"
    held = bridge_io.format_holders([tuple(h) for h in note.get("holders", [])])
    return (
        f"ccbridge.il v1 stopped its poller after seq {note['seq']} at {when} "
        f"because req.il could not be deleted (holders then: {held}). This is "
        "v1's designed stop, not a load failure: ccbridge.il IS loaded. It stays "
        "stopped until someone types ccbridgewatch or Allegro restarts."
    )


def check_v1_stop(iodir: str, seq: str, digest: str, parsed: dict) -> str | None:
    """Detect ccbridge.il v1 stopping itself at the response that caused it.

    v1 deletes req.il before it responds and stops polling when that delete
    fails. So a response without "bridge: 2" while req.il still holds exactly
    our bytes means v1 has just stopped. The leftover is removed, because v1's
    ccbridgewatch would otherwise run it again.
    """
    if parsed.get("bridge") == "2":
        return None
    req = os.path.join(iodir, REQ)
    if _digest_of(req) != digest:
        return None
    found = bridge_io.holders(req)
    status, _err = bridge_io.remove_with_retry(req, REMOVE_BUDGET)
    note = {"channel": "rw", "seq": seq, "time": time.time(),
            "holders": [[pid, name] for pid, name in found],
            "leftover": status}
    try:
        state = bridge_io.load_client_state(iodir)
        state["v1_stop"] = note
        bridge_io.save_client_state(iodir, state)
    except (bridge_io.WriteRefused, OSError):
        pass
    leftover = {"removed": "removed", "absent": "gone (removed by someone else)",
                "held": "still held"}[status]
    return V1_STOP_WARNING.format(holders=bridge_io.format_holders(found),
                                  leftover=leftover)


def _clear_v1_stop(iodir: str) -> None:
    """Drop the v1-stop note after a reply; a malformed note is dropped too."""
    try:
        state = bridge_io.load_client_state(iodir)
        if "v1_stop" in state or "warning" in state:
            state.pop("v1_stop", None)
            bridge_io.save_client_state(iodir, state)
    except (bridge_io.WriteRefused, OSError):
        pass


# ------------------------------------------------------------------ diagnosis

def _fmt_s(x: float) -> str:
    return f"{x:.0f}" if x >= 10 else f"{x:.1f}"


def state_summary(iodir: str = IO_DIR) -> str:
    """One line on poller.state for allegro_status."""
    if not iodir:
        return "poller.state: none, there is no IO directory"
    state = bridge_io.read_state(os.path.join(iodir, STATE), STATE_BANNER)
    if not state:
        return "poller.state: absent (ccbridge.il v1, or v2 never armed)"
    age = ("remote, age not comparable" if bridge_io.is_remote(iodir)
           else f"heartbeat {_fmt_s(state['age_s'])}s ago")
    return (
        f"poller.state (unverified): v{state.get('bridge', '?')} session "
        f"{state.get('session', '?')}, {age}, reason {state.get('reason', '?')}, "
        f"armed {state.get('armed', '?')}, busy {state.get('busy', '?')}, "
        f"claim_fails {state.get('claim_fails', '?')}, graves {state.get('graves', '?')}, "
        f"last_claim {state.get('last_claim') or '-'} / last_seq {state.get('last_seq') or '-'}"
    )


def v1_stop_line(iodir: str = IO_DIR) -> str | None:
    state = bridge_io.load_client_state(iodir)
    if state.get("warning"):
        return "v1 stop note: " + state["warning"]
    note = state.get("v1_stop")
    if not note or note.get("channel") != "rw":
        return None
    return "v1 stop note: " + _v1_stop_text(note)


def owner_lines(iodir: str, procs: list | None) -> list[str]:
    """Which Allegro owns the IO directory, for allegro_status and the diagnosis.

    procs is bridge_io.running_allegro(), or None when it is unknown.
    """
    if not iodir:
        return []
    owner = bridge_io.read_owner(iodir)
    if owner is None:
        lines = [f"owner: none, there is no {bridge_io.OWNER_LOCK}, so no Allegro owns the IO "
                 "directory. Type ccbridgewatch in the Allegro that should run requests (an "
                 "older ccbridge.il never creates the file)."]
    else:
        found = owner["holders"]
        who = (f"owner: session {owner['token'] or 'unreadable'} (unverified), "
               f"{bridge_io.OWNER_LOCK} held by: {bridge_io.format_holders(found)}")
        pids = {p["pid"] for p in procs or []}
        if not found:
            who += (". It was left behind by an Allegro that has ended, or the holder cannot "
                    "be seen; ccbridgewatch in Allegro takes over a file nobody holds.")
        elif not any(pid in pids or re.search("allegro|apd", name, re.I) for pid, name in found):
            who += (". That is not an Allegro: a program started from Allegro inherited the "
                    "file and outlived it. No Allegro can run requests until you close that "
                    "program, then type ccbridgewatch.")
        lines = [who]
    if len(procs or []) > 1:
        lines.append("Only the owner runs requests. To switch, type ccbridgeunwatch in the "
                     "owner, then ccbridgewatch in the other Allegro.")
    return lines


def _is_default(iodir: str) -> bool:
    return bool(IO_DIR and iodir) and (os.path.normcase(os.path.abspath(iodir))
                                       == os.path.normcase(os.path.abspath(IO_DIR)))


def _old_poller_line(iodir: str, since: float | None) -> str | None:
    """A line when something still polls the directory older versions used.

    Any local account may be able to write that directory, so only the
    modification time of its poller.state is looked at (lstat: no link is
    followed, nothing is opened), and it is reported as unverified.
    """
    if since is None or os.environ.get(bridge_io.TEST_ENV) == "1" or not _is_default(iodir):
        return None
    path = os.path.join(OLD_IO_DIR, STATE)
    try:
        if os.lstat(path).st_mtime <= since:
            return None
    except OSError:
        return None
    return (f"{path} changed after this request was sent (unverified: only its time was "
            "read). The ccbridge.il loaded in Allegro is probably an older version that "
            f"still uses that directory instead of {iodir}: update ccbridge.il, then "
            "restart Allegro.")


def diagnose_timeout(iodir: str, seq: str, sent: bool, timeout: float,
                     since: float | None = None, trigger: str = "") -> str:
    """Explain a timeout from disk and poller.state facts only.

    It never states that ccbridge.il is not loaded: only a live STATUS_PROBE
    answer may speak about that. (The old "which means the file is not loaded"
    branch sent a session hunting a healthy ccbridge.il on 2026-09-07 and again
    on 2026-09-18.)
    """
    if not iodir:
        return NO_IO_DIR
    lines: list[str] = []
    old = _old_poller_line(iodir, since)
    if old:
        lines.append(old)
    remote = bridge_io.is_remote(iodir)
    start = None
    running = "allegro.exe could not be listed"
    procs = None
    if remote:
        lines.append("The IO directory is remote: local allegro.exe checks do not apply to it.")
    else:
        procs = bridge_io.running_allegro()
        if procs is None:
            lines.append("Could not list allegro.exe processes (the PowerShell query failed).")
        else:
            running = f"{len(procs)} allegro.exe running"
            if not procs:
                lines.append("allegro.exe is not running.")
            elif len(procs) > 1:
                lines.append(f"{len(procs)} allegro.exe processes are running.")
            else:
                start = procs[0].get("start_epoch")
    lines.extend(owner_lines(iodir, procs))

    state = bridge_io.read_state(os.path.join(iodir, STATE), STATE_BANNER)
    client_state = bridge_io.load_client_state(iodir)
    if client_state.get("warning"):
        lines.append(client_state["warning"])
    note = client_state.get("v1_stop")
    if note and note.get("channel") != "rw":
        note = None
    note_current = bool(note) and (start is None or note["time"] >= start - SESSION_SLACK_S)
    enable = os.path.isfile(os.path.join(iodir, ENABLE))

    if state:
        session = state.get("session")
        current = None
        if start is not None and session and int(session) > 0:
            current = int(session) >= start - SESSION_SLACK_S
        if current is False:
            if note_current:
                lines.append(_v1_stop_text(note))
            else:
                lines.append("poller.state predates this Allegro session: ccbridge.il v2 "
                             "has not armed a poller in this session.")
        else:
            lines.extend(_state_lines(iodir, state, remote, current, running))
            if current is None and note:
                lines.append("Also on record: " + _v1_stop_text(note))
    elif note_current:
        lines.append(_v1_stop_text(note))
    elif enable:
        lines.append(
            "No poller heartbeat: this session runs ccbridge.il v1 (or none), so from "
            "disk it cannot be told whether v1 is loaded but stopped, never armed, or "
            "blocked. Check the Allegro console for 'polling stopped' / 'auto-watch'.")
    else:
        lines.append(
            "The polling fallback is not armed for this machine: there is no "
            f"'{ENABLE}' marker in {iodir}, so sendcmd is the only transport and "
            "a silent sendcmd leaves no way in. Either type 'ccbridgewatch' in "
            "the Allegro command line for this session, or create the marker to "
            "arm the poller at every start. The marker is opt-in per machine "
            "because an armed poller runs whatever SKILL lands in req.il; keep "
            "it local and outside any folder you distribute.")

    if _v1_out_tmp(iodir, since)[0]:
        lines.append(f"ccbridge.il v1 is executing a request ({OUT_TMP} is open and "
                     "newer than this request).")

    if sent:
        if "No Allegro found" in trigger:
            lines.append("allegro_sendcmd reported 'No Allegro found'; the request "
                         "depended on the poller alone.")
        elif trigger.startswith("sendcmd not run"):
            lines.append(trigger)
        else:
            lines.append(
                "allegro_sendcmd exited without 'No Allegro found', but that only "
                "means it matched some window whose title contains 'Allegro'. It "
                "reports success even when the message is never acted on, so its "
                "silence is NOT evidence of delivery.")
    if enable and timeout < POLL_GRACE:
        lines.append(
            f"{timeout}s is too short for the poller's {POLL_INTERVAL}s tick to have "
            "fired. This timeout says nothing about whether the poller is running -- "
            "retry with a longer --timeout before concluding anything.")
    return "\n".join(lines)


NOT_ARMED_TEXT = ("poller not armed (never armed, auto-arm failed, or stopped) — "
                  "type ccbridgewatch in Allegro or restart it")


def _state_lines(iodir: str, state: dict, remote: bool, current,
                 running: str = "allegro.exe could not be listed") -> list[str]:
    """Diagnosis lines from a poller.state that is not known to be older than
    the running session. current is True (it belongs to the one running
    allegro.exe), or None (that cannot be told); running says how many
    allegro.exe run, for the None case."""
    loaded = " ccbridge.il v2 IS loaded." if current else ""
    when = state.get("time", "?")
    if state.get("reason") == "stopped":
        return [f"poller stopped by ccbridgeunwatch at {when}.{loaded} "
                "Type ccbridgewatch in Allegro to arm it again."]
    if state.get("armed") == "no":
        return [f"{NOT_ARMED_TEXT}. poller.state (unverified): reason "
                f"{state.get('reason', '?')} at {when}.{loaded}"]
    if remote:
        facts = state_summary(iodir)
        return ["remote: heartbeat age not comparable. " + facts]
    age = state.get("age_s", 1e9)
    if age > FRESH_S and current is not True:
        return [f"heartbeat is {_fmt_s(age)}s old; cannot tell whether it belongs to "
                f"the running Allegro ({running})."]
    if age > FRESH_S:
        return [f"last poller heartbeat {_fmt_s(age)} s ago: Allegro's main window is "
                "not processing messages (long SKILL, blocking call or hang), so the "
                "700 ms timer is not firing."]
    if state.get("busy") == "yes":
        secs = state.get("busy_ticks", 0) * POLL_INTERVAL
        return [f"poller alive and executing claim {state.get('last_claim') or '?'} for "
                f"~{_fmt_s(secs)} s. The read-write busy flag is never cleared "
                "automatically: if Allegro is idle and this does not change, type "
                "ccbridgereset in Allegro."]
    if state.get("claim_fails", 0) > 0:
        req = os.path.join(iodir, REQ)
        now = (bridge_io.format_holders(bridge_io.holders(req))
               if os.path.exists(req) else "req.il is gone now")
        return [f"poller alive but could not claim req.il {state['claim_fails']} times; "
                f"last error (unverified): {state.get('last_error') or '-'}; holders now: {now}."]
    if state.get("stale_pending") == "yes":
        return ["a pre-session stale req.il is locked; it will be discarded, never run."]
    if state.get("posted_ticks", 0) >= 3:
        secs = state["posted_ticks"] * POLL_INTERVAL
        return [f"the poller posted the request ~{_fmt_s(secs)} s ago but Allegro has not "
                "run the posted command: an interactive command or modal dialog is active."]
    return ["poller alive; the request had not been picked up yet."]


# ------------------------------------------------------------------ evaluate

def _trigger(command: str, sendcmd: str | None) -> str:
    """Run allegro_sendcmd; never fatal, the poller is the real transport."""
    try:
        exe = find_sendcmd(sendcmd)
    except BridgeError as exc:
        return f"sendcmd not run: {exc}"
    try:
        proc = subprocess.run(
            [exe], input=f"{command}\n", capture_output=True, text=True,
            timeout=30, creationflags=NO_WINDOW,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return f"sendcmd not run: {type(exc).__name__}: {exc}"
    return ((proc.stdout or "") + (proc.stderr or "")).strip()


def _orphan_hint(found: list) -> str:
    names = " ".join(name.lower() for _pid, name in found)
    if "allegro" in names:
        return ("held by allegro.exe: a v1 bridge may still be executing an earlier "
                "request, or v1 leaked its load() handle after an error. If it "
                "persists, restart Allegro or deploy ccbridge.il v2.")
    if "python" in names:
        return "Another ccbridge client (python) holds it."
    if found:
        return "A scanner or another process holds it; retry once it lets go."
    return "The holder could not be identified (a kernel-mode scanner is not listed)."


def _make_iodir(iodir: str) -> None:
    """Create the IO directory; the default one never brings a profile folder with it.

    A profile folder made here would inherit the permissions of its parent,
    which on a drive root lets other accounts write. So the default directory
    is made one level at a time below a profile that must already exist.
    default_iodir() refused a missing profile at import; this covers one that
    disappeared since.
    """
    if not _is_default(iodir):
        os.makedirs(iodir, exist_ok=True)
        return
    for path in (os.path.dirname(IO_DIR), IO_DIR):
        try:
            os.mkdir(path)
        except FileExistsError:
            pass
        except OSError as exc:
            raise BridgeError(
                f"NOT SENT: the IO directory {IO_DIR} could not be created ({exc}). "
                "The USERPROFILE folder must already exist and be writable. Nothing "
                "was written.") from None


def evaluate(code: str, *, iodir: str = IO_DIR, timeout: float = 30.0,
             command: str = CONSOLE_TRIGGER, send: bool = True,
             sendcmd: str | None = None, check: bool = True,
             legacy_wrap: bool = False, design: str | None = None) -> dict:
    """Run SKILL code in the live Allegro session and return the parsed response.

    design names the design the code is meant for: a file name, or a full path
    when it contains a slash or backslash, in any case. When another design is
    open the code is not evaluated and the error starts with "NOT RUN:". The
    check runs once, right before the code: work the code queues with
    axlShellPost runs later, whatever design is open by then.

    The default trigger runs ccBridgeExec from the Allegro console's own SKILL
    context, because that is the one context that behaved correctly in every
    tested combination. The registered "ccbridge" command reached through
    --via-command is a working alternative, kept for comparison.

    This docstring used to claim that a registered command runs inside an outer
    transaction Allegro rolls back, silently discarding every database write
    made that way. That was the 2026-07-31 misdiagnosis that docs/limits.md
    describes in its dbid:removed section: the dbid returned by one bridge call
    prints as dbid:removed on the next, which looks exactly like a rollback.
    Enumerating the design afterwards found all 8 objects still present, and
    cookbook's basics topic now warns against reading dbid:removed that way.

    Cadence's own axlCmdRegister page rules the claim out independently: undo is
    opt-in via ?undo ("If t, command can be undone"), and a command that wants
    it must "utilize axlDBTransaction APIs around database changes" itself.
    Allegro supplies no implicit transaction, and ccbridge.il registers ccbridge
    without ?undo, so there was never an outer transaction to roll back. All
    three contexts persist database writes; see the trigger-string section of
    docs/limits.md.

    Returns {status, output, result, seq, trigger, bridge, claim, capture,
    warnings}. Raises BridgeError whose first line starts with one of
    "NOT SENT:", "NOT RUN:", "CLAIMED, NO REPLY:" or "UNKNOWN:" once a send
    was attempted; a req_check rejection keeps its own text and touches
    nothing on disk.

    check=False skips the req_check gate. Only for a heuristic false positive
    you have read and understood. legacy_wrap=True sends the pre-v2 wrapper;
    it exists for compatibility tests only.
    """
    # A NaN or infinite timeout would pass max()/min() unchanged and make
    # Lock.acquire raise (ValueError / OverflowError) instead of a verdict.
    try:
        timeout = float(timeout)
    except (TypeError, ValueError):
        raise BridgeError("NOT SENT: timeout must be a number of seconds; "
                          "nothing was written.") from None
    if not math.isfinite(timeout) or not 0 < timeout <= TIMEOUT_MAX:
        raise BridgeError(f"NOT SENT: timeout must be a finite number of seconds in "
                          f"(0, {TIMEOUT_MAX:g}], got {timeout!r}; nothing was written.")

    if not iodir:
        raise BridgeError(f"NOT SENT: {NO_IO_DIR} Nothing was written.")
    if design is not None:
        design = check_design(design)
        if legacy_wrap:
            raise BridgeError("NOT SENT: design cannot be combined with legacy_wrap. "
                              "Nothing was written.")
        problems = _open_ends(code)
        if problems:
            raise BridgeError("NOT SENT: with design, the code must be complete on its own: "
                              + "; ".join(problems) + ". Nothing was written.")

    # Gate first, and only then touch the channel. The seq is a placeholder:
    # the checks are syntactic, so the verdict does not depend on it.
    if check:
        problems = req_check.check_text(wrap(code, "0", legacy_wrap, design))
        if problems:
            raise BridgeError(
                "req_check rejected the request; nothing was written or sent.\n  "
                + "\n  ".join(problems)
                + "\nRequest-file line N maps to your code line N-2 "
                "(the wrapper prepends 2 lines).\n"
                "Bypass with --no-check / check=False only if this is a false positive."
            )

    bridge_io.guard_path(iodir)
    _make_iodir(iodir)
    wait = min(max(float(timeout), LOCK_WAIT_MIN), LOCK_WAIT_MAX)
    with contextlib.ExitStack() as stack:
        try:
            stack.enter_context(bridge_io.client_lock(iodir, wait))
        except bridge_io.LockBusy as exc:
            raise BridgeError(
                f"NOT SENT: another ccbridge client holds {LOCK} ({exc.holder}); "
                f"waited {_fmt_s(wait)} s. Nothing was written.") from None
        except bridge_io.LockUnavailable as exc:
            raise BridgeError(
                f"NOT SENT: {LOCK} could not be opened ({exc.error}). Nothing was "
                "written. Someone must fix or remove that file.") from None
        return _evaluate_locked(code, iodir, timeout, command, send, sendcmd, legacy_wrap,
                                design)


def _evaluate_locked(code, iodir, timeout, command, send, sendcmd, legacy_wrap,
                     design) -> dict:
    warnings: list[str] = []
    for name in (RESP, DONE):
        status, err = bridge_io.remove_with_retry(os.path.join(iodir, name), 0.5)
        if status == "held":
            warnings.append(f"an old {name} could not be removed ({err}); replies are "
                            "matched by seq, so it cannot be mistaken for this one.")

    req = os.path.join(iodir, REQ)
    if os.path.lexists(req):
        status, err = bridge_io.remove_with_retry(req, REMOVE_BUDGET)
        if status == "held":
            found = bridge_io.holders(req)
            raise BridgeError(
                f"NOT SENT: an earlier {REQ} is still in {iodir} and could not be "
                f"removed ({err}); held by: {bridge_io.format_holders(found)}. Nothing "
                "was written and the sequence counter did not advance.\n"
                + _orphan_hint(found))
    bridge_io.sweep_tmp(iodir, "req-", TMP_MAX_AGE)

    counter = read_counter(iodir) + 1
    seq = f"{counter}-{secrets.token_hex(4)}"
    request = wrap(code, seq, legacy_wrap, design)
    # The digest is known before the install, so the withdraw below can
    # recognise our req.il even if an interrupt lands inside atomic_write.
    expected = bridge_io.normalize_eol(request).encode("utf-8")
    digest = hashlib.sha256(expected).hexdigest()
    started = time.time()

    key = _register(iodir, seq, digest, started)
    parsed = None
    verdict = None
    trigger = ""
    interrupted = True
    not_sent = False
    try:
        # The try is entered before req.il exists, so no instruction
        # after the install runs outside the withdraw.
        try:
            data = bridge_io.atomic_write(iodir, REQ, request, f"req-{os.getpid()}-{seq}.tmp",
                                          budget_s=REMOVE_BUDGET)
        except bridge_io.WriteRefused as exc:
            not_sent = True
            raise BridgeError(
                f"NOT SENT: {REQ} could not be installed ({exc.error}); held by: "
                f"{bridge_io.format_holders(exc.holders)}. Nothing was sent.") from None
        except OSError as exc:
            not_sent = True
            raise BridgeError(
                f"NOT SENT: the request file could not be written ({exc}).") from None
        if data != expected:                    # atomic_write's own encoding changed
            digest = hashlib.sha256(data).hexdigest()
            _unregister(key)
            key = _register(iodir, seq, digest, started)
        err = write_counter(iodir, counter)
        if err:
            warnings.append(f"{SEQ_FILE} could not be updated ({err}).")
        if send:
            trigger = _trigger(command, sendcmd)
        parsed = _wait_response(iodir, seq, time.monotonic() + max(0.0, float(timeout)))
        interrupted = False
    finally:
        # Runs for KeyboardInterrupt and SystemExit too. An interrupted
        # caller cannot receive a late reply, so it does not linger.
        try:
            if parsed is None and not not_sent:
                try:
                    verdict = withdraw(iodir, seq, digest,
                                       linger=0.0 if interrupted else WITHDRAW_LINGER,
                                       since=started)
                except Exception as exc:                    # noqa: BLE001
                    verdict = Verdict("UNKNOWN", f"UNKNOWN: withdrawing seq {seq} "
                                      f"failed ({type(exc).__name__}: {exc}).")
        finally:
            _unregister(key)

    if parsed is None and verdict is not None and verdict.response is not None:
        parsed = verdict.response
        warnings.append(f"the reply arrived after the {timeout}s timeout, while the "
                        "request was being withdrawn.")
    if parsed is not None:
        res = _finish(iodir, seq, digest, parsed, trigger, warnings)
        if design is not None:
            _raise_on_mismatch(res, design)
        return res

    raise BridgeError(
        f"{verdict.text}\n"
        f"timed out after {timeout}s waiting for Allegro (seq {seq}).\n"
        + diagnose_timeout(iodir, seq, send, timeout, started, trigger)
    )


def _raise_on_mismatch(res: dict, design: str) -> None:
    """NOT RUN when the reply is the tag wrap() returns for another design.

    The tag holds the request's own random seq, so a value the caller's code
    returns is not taken for it. The open design is quoted as SKILL printed it.
    """
    head = f'("{DESIGN_TAG} {res["seq"]}" '
    if res["status"] != "ok" or not res["result"].startswith(head):
        return
    opened = bridge_io._clean(res["result"][len(head):].removesuffix(")"), 300)
    raise BridgeError("\n".join(
        [f'NOT RUN: request seq {res["seq"]} is for design "{design}", but the open design '
         f"is {opened}; the code was not evaluated."] + res["warnings"]))


def _finish(iodir, seq, digest, parsed, trigger, warnings) -> dict:
    map_sentinel(parsed)
    stop = check_v1_stop(iodir, seq, digest, parsed)
    if stop:
        warnings.append(stop)
    else:
        _clear_v1_stop(iodir)
    if parsed.get("capture") == "no":
        warnings.append("Allegro could not open the output capture for this request, so "
                        "OUTPUT is empty; printed output went to the Allegro console.")
    for name in (RESP, DONE):
        try:
            os.remove(os.path.join(iodir, name))
        except OSError:
            pass
    parsed.pop("complete", None)
    parsed["trigger"] = trigger
    parsed["warnings"] = warnings
    return parsed


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Evaluate SKILL in a live Allegro session.")
    ap.add_argument("code", nargs="?", help="SKILL code to evaluate")
    ap.add_argument("--file", help="read SKILL code from a file instead")
    ap.add_argument("--ping", action="store_true", help="round-trip check")
    ap.add_argument("--via-command", action="store_true",
                    help="trigger the registered ccbridge command instead of the "
                         "console context; writes persist either way, this is for "
                         "comparison")
    ap.add_argument("--no-send", action="store_true",
                    help="drop the request only; rely on ccbridgewatch polling")
    ap.add_argument("--no-check", action="store_true",
                    help="skip the req_check gate; a real hit wedges the bridge")
    ap.add_argument("--timeout", type=float, default=30.0)
    ap.add_argument("--iodir", default=IO_DIR,
                    help="bridge IO directory; ccBridgeDir in ccbridge.il must name the "
                         "same one (default: <USERPROFILE>/.ccbridge/<computer name>)")
    ap.add_argument("--design", help="run only if this design is open: a file name, or a "
                    "full path (case and slash direction do not matter)")
    ap.add_argument("--sendcmd", help="explicit path to allegro_sendcmd.exe")
    ap.add_argument("--raw", action="store_true", help="print output section too")
    args = ap.parse_args(argv)

    if args.ping:
        code = PING
    elif args.file:
        with open(args.file, "r", encoding="utf-8") as fh:
            code = fh.read()
    elif args.code:
        code = args.code
    else:
        code = sys.stdin.read()

    if not code.strip():
        ap.error("no SKILL code given")

    try:
        res = evaluate(
            code,
            iodir=args.iodir,
            timeout=args.timeout,
            command=REGISTERED_TRIGGER if args.via_command else CONSOLE_TRIGGER,
            send=not args.no_send,
            sendcmd=args.sendcmd,
            check=not args.no_check,
            design=args.design,
        )
    except BridgeError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    for w in res.get("warnings", []):
        print(f"WARNING: {w}", file=sys.stderr)
    if args.raw or res["status"] != "ok":
        print(f"status: {res['status']}")
        if res["output"].strip():
            print("--- output ---")
            print(res["output"].rstrip())
            print("--- result ---")
    print(res["result"])
    return 0 if res["status"] == "ok" else 1


if __name__ == "__main__":
    raise SystemExit(main())
