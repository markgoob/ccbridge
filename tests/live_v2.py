"""Live acceptance harness for ccbridge v2 (phases l1, l2 and l3).

NOT an offline test: unittest does not collect it, and it refuses to run
unless every one of these holds:

  * --live, --pid <n> and --drawing <name> are all given;
  * CCBRIDGE_TEST is not "1" (that switch exists to keep tests off this bridge);
  * exactly one allegro.exe is running, its pid is <n>, and no apd.exe runs;
  * a status probe answered by that session reports drawing <name>.

Phase l3 is about two Allegro on one IO directory. It also needs --pid2 <m>,
and instead of "exactly one" the running allegro.exe must be exactly the set
the step expects, with owner.lock held by the one it expects (see PROCESSES).
Both sessions, and the new one started for L17, have a drawing with the same
file name <name> open (scratch copies in different folders will do).

The gate is re-checked before every step. Every request this harness sends
starts with a guard that raises "ccbridge live test: wrong drawing" unless
lowerCase(axlGetDrawingName()) is <name>, so a request that reaches the wrong
session does nothing. (The guard adds one line: in an error message,
request-file line N is guard-prefixed code line N-2.)

    phase l1, deployed ccbridge.il is v1:  python tests/live_v2.py --live --pid N --drawing X --phase l1
    phase l2, deployed ccbridge.il is v2:  python tests/live_v2.py --live --pid N --drawing X --phase l2
    phase l3, --pid owns, --pid2 refused:  python tests/live_v2.py --live --pid N --pid2 M --drawing X --phase l3
    one step:                              ... --steps L4,L9

L16 and L17 print what somebody has to do in the Allegro windows and wait for
the effect; they start and close nothing themselves. Run l3 in order: L17
starts from the state L16 leaves behind.

Each step prints PASS or FAIL with its evidence. Steps that write into the IO
directory (L3, L6, L7, L11, L13, L14, L-scope) create only request files and
test fixtures there; nothing here writes pcbenv. It is written for a
human-attended run against a scratch copy of a board; watch the first run of
each step, since it also tests the harness itself.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import multiprocessing
import os
import random
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import allegro_eval as ae  # noqa: E402
import bridge_io  # noqa: E402

DEFAULT_SKILL = "C:/SPB_Data/pcbenv/ccbridge.il"
STATE_BANNER = ae.STATE_BANNER
COUNTER_CODE = "ccbT_n = plus(if(boundp('ccbT_n) ccbT_n 0) 1)"
SAFE_NAME = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")


class Refused(Exception):
    pass


def drawing_base(path: str) -> str:
    """File name part of the path axlGetDrawingName() reports (it is a full path)."""
    return re.split(r"[\\/]", path)[-1]


def guard_for(drawing: str) -> str:
    # axlGetDrawingName() returns the full path; compare its file name only.
    return ('unless( equal(lowerCase(car(last(parseString(axlGetDrawingName() "/\\\\")))) "%s") '
            'error("ccbridge live test: wrong drawing"))\n' % drawing.lower())


def count_processes(name: str) -> int | None:
    script = f"@(Get-Process -Name {name} -ErrorAction SilentlyContinue).Count"
    exe = bridge_io.POWERSHELL if os.path.isfile(bridge_io.POWERSHELL) else "powershell"
    try:
        out = subprocess.run([exe, "-NoProfile", "-NonInteractive", "-Command", script],
                             stdin=subprocess.DEVNULL, capture_output=True, text=True,
                             timeout=20, creationflags=bridge_io.NO_WINDOW).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None
    return int(out) if out.isdigit() else None


def probe_drawing(iodir: str, send: bool) -> str:
    res = ae.evaluate(ae.STATUS_PROBE, iodir=iodir, timeout=15, send=send)
    strings = re.findall(r'"([^"]*)"', res["result"])
    return strings[1] if len(strings) > 1 else ""


# Phase l3: which allegro.exe must be running when a step starts, and which of
# them must own the IO directory.
PROCESSES = {"L15": (("pid", "pid2"), "pid"), "L16": (("pid", "pid2"), "pid"),
             "L17": (("pid2",), "pid2")}


def owner_pids(iodir: str) -> list[int]:
    return [pid for pid, _ in (bridge_io.read_owner(iodir) or {"holders": []})["holders"]]


def r0_gate(args, step: str = "") -> None:
    """Raise Refused unless the gate above holds right now."""
    if os.environ.get(bridge_io.TEST_ENV) == "1":
        raise Refused("CCBRIDGE_TEST=1 is set; this harness talks to the live bridge")
    procs = bridge_io.running_allegro()
    if procs is None:
        raise Refused("could not list allegro.exe processes")
    names, owner = PROCESSES.get(step, (("pid",), None))
    wanted = sorted(getattr(args, n) for n in names)
    found = sorted(p["pid"] for p in procs)
    if found != wanted:
        raise Refused(f"need exactly these allegro.exe: {wanted}, found {found}")
    if owner and owner_pids(args.iodir) != [getattr(args, owner)]:
        raise Refused(f"owner.lock must be held by pid {getattr(args, owner)} alone, "
                      f"found {owner_pids(args.iodir)}")
    apd = count_processes("apd")
    if apd != 0:
        raise Refused(f"apd.exe must not run (count: {apd})")
    drawing = probe_drawing(args.iodir, args.send)
    if drawing_base(drawing).lower() != args.drawing.lower():
        raise Refused(f"the session reports drawing {drawing!r}, not {args.drawing!r}")


class Live:
    def __init__(self, args):
        self.args = args
        self.iodir = args.iodir
        self.skill = args.skill
        self.send = args.send
        self.guard = guard_for(args.drawing)
        self.results: list[tuple[str, bool, str]] = []

    # -------------------------------------------------------------- helpers
    def ev(self, code: str, timeout: float = 20.0, send: bool | None = None, **kw) -> dict:
        return ae.evaluate(self.guard + code, iodir=self.iodir, timeout=timeout,
                           send=self.send if send is None else send, **kw)

    def ping(self, timeout: float = 10.0) -> dict:
        return self.ev(ae.PING, timeout=timeout)

    def state(self) -> dict:
        return bridge_io.read_state(os.path.join(self.iodir, "poller.state"), STATE_BANNER) or {}

    def wait_state(self, pred, seconds: float) -> dict:
        end = time.time() + seconds
        st = self.state()
        while time.time() < end:
            st = self.state()
            if st and pred(st):
                return st
            time.sleep(0.5)
        return st

    def path(self, name: str) -> str:
        return os.path.join(self.iodir, name)

    def skill_path(self, name: str) -> str:
        return self.path(name).replace("\\", "/")

    def report(self, name: str, ok: bool, evidence: str) -> bool:
        print(f"{'PASS' if ok else 'FAIL'} {name}: {evidence}", flush=True)
        self.results.append((name, ok, evidence))
        return ok

    @staticmethod
    def claim_n(res: dict) -> int:
        m = re.match(r"^\d+-(\d+)$", res.get("claim", ""))
        return int(m.group(1)) if m else -1

    def raw_request(self, seq: str, body: str) -> str:
        return ae.wrap(self.guard + body, seq)

    # -------------------------------------------------------------- steps
    def step_V1A(self) -> bool:
        """New Python, v1 SKILL: runtime error and ping alternate 20 times."""
        pings, errors, stops = 0, 0, []
        for _ in range(20):
            err = self.ev("firstN(list(1 2) 1)")
            errors += err["status"] == "error"
            stops += [w for w in err["warnings"] if "v1 stops its poller" in w]
            res = self.ping()
            pings += res["status"] == "ok"
            stops += [w for w in res["warnings"] if "v1 stops its poller" in w]
        return self.report("V1-A", pings == 20 and errors == 20 and not stops,
                           f"pings ok {pings}/20, errors reported {errors}/20, v1-stop "
                           f"warnings {len(stops)}")

    def step_L1(self) -> bool:
        """Incident repro on v2: error / ping x20, no graves, no claim failures."""
        bad = []
        last = None
        for i in range(20):
            err = self.ev("firstN(list(1 2) 1)")
            if not (err["status"] == "error" and "undefined function" in err["output"]
                    and err["result"] == "see OUTPUT section"):
                bad.append(f"error #{i}: {err['status']} {err['result']!r}")
            t0 = time.time()
            last = self.ping()
            if last["status"] != "ok" or time.time() - t0 > 3.0:
                bad.append(f"ping #{i}: {last['status']} in {time.time() - t0:.1f}s")
        st = self.wait_state(lambda s: s.get("last_seq") == last["seq"], 15)
        ok = (not bad and st.get("claim_fails") == 0 and st.get("graves") == 0
              and st.get("last_seq") == last["seq"])
        return self.report("L1", ok, f"problems {bad[:3]}, state claim_fails "
                           f"{st.get('claim_fails')} graves {st.get('graves')} last_seq "
                           f"{st.get('last_seq')} (ping {last['seq']})")

    def step_L3(self) -> bool:
        """An old in-place writer holds req.il: nothing runs until it closes, then once."""
        self.ev("ccbT_n = 0")
        seq = "L3-" + secrets.token_hex(4)
        text = self.raw_request(seq, COUNTER_CODE)
        half = len(text) // 2
        fails_during = None
        early = False
        with bridge_io.client_lock(self.iodir, 30):
            for name in ("resp.txt", "resp.done"):
                bridge_io.remove_with_retry(self.path(name), 1.0)
            with open(self.path("req.il"), "w", encoding="utf-8", newline="\n") as fh:
                fh.write(text[:half])
                fh.flush()
                time.sleep(3)
                fails_during = self.state().get("claim_fails")
                early = os.path.exists(self.path("resp.done"))
                fh.write(text[half:])
                fh.flush()
                time.sleep(2)
                early = early or os.path.exists(self.path("resp.done"))
            got = ae._wait_response(self.iodir, seq, time.monotonic() + 20)
        n = self.ev("ccbT_n")
        st = self.state()
        ok = (not early and (fails_during or 0) >= 1 and got is not None
              and got["status"] == "ok" and n["result"] == "1" and st.get("claim_fails") == 0)
        return self.report("L3", ok, f"answered while held {early}, claim_fails while held "
                           f"{fails_during}, reply {got and got['status']}, ccbT_n "
                           f"{n['result']}, claim_fails now {st.get('claim_fails')}")

    def step_L4(self) -> bool:
        """A claimed file held open goes on the retry list; polling continues."""
        first = self.ev("ccbT_p = infile(ccBridgeCurRun) t")
        st = self.wait_state(lambda s: s.get("graves", 0) >= 1, 15)
        graves_held = st.get("graves")
        pings = sum(self.ping()["status"] == "ok" for _ in range(5))
        self.ev("close(ccbT_p) t")
        st = self.wait_state(lambda s: s.get("graves", 1) == 0, 25)
        runs = [n for n in os.listdir(self.iodir) if re.match(r"^run-.*\.il$", n)]
        ok = first["status"] == "ok" and (graves_held or 0) >= 1 and pings == 5 \
            and st.get("graves") == 0 and not runs
        return self.report("L4", ok, f"graves while held {graves_held}, pings {pings}/5, "
                           f"graves after close {st.get('graves')}, run-*.il left {runs}")

    def step_L5(self) -> bool:
        """A child process inherits the claimed files: graves, never a stop."""
        first = self.ev('ccbT_c = ipcBeginProcess("cmd.exe /c ping -n 20 127.0.0.1") t')
        st = self.wait_state(lambda s: s.get("graves", 0) >= 2, 15)
        graves_held = st.get("graves")
        pings, end = 0, time.time() + 20
        total = 0
        while time.time() < end:
            total += 1
            pings += self.ping()["status"] == "ok"
            time.sleep(1)
        st = self.wait_state(lambda s: s.get("graves", 1) == 0, 40)
        ok = first["status"] == "ok" and (graves_held or 0) >= 2 and pings == total \
            and st.get("graves") == 0
        return self.report("L5", ok, f"graves with child {graves_held}, pings {pings}/{total}, "
                           f"graves after child exit {st.get('graves')}")

    def step_L6(self) -> bool:
        """Duplicate triggers run a request once."""
        req = self.skill_path("req.il")
        lines = [f'ccBridgeSeq = "dup1"', "or( errset( setq( ccBridgeRaw progn(",
                 "ccbT_d = plus(if(boundp('ccbT_d) ccbT_d 0) 1)",
                 ")) t) setq( ccBridgeRaw 'ccBridgeReqError))"]
        writes = "\n".join('            fprintf(p "%%s\\n" "%s")' % ln.replace('"', '\\"')
                           for ln in lines)
        code = (
            "ccbT_d = 0\n"
            "defun( ccbTDup (w i e)\n"
            "    let( (p)\n"
            f'        p = outfile("{req}" "w")\n'
            "        when( p\n"
            f"{writes}\n"
            "            close(p))\n"
            '        for( k 1 5 axlShellPost("ccbridge"))\n'
            "        t))\n"
            "ccbT_tid1 = axlUIWTimerAdd(nil 3000 t 'ccbTDup)\n"
            "t")
        first = self.ev(code)
        time.sleep(8)
        query = self.ev("ccbT_d")
        step = self.claim_n(query) - self.claim_n(first)
        ok = first["status"] == "ok" and query["result"] == "1" and step == 2
        return self.report("L6", ok, f"ccbT_d {query['result']}, claim counter advanced {step} "
                           f"({first.get('claim')} -> {query.get('claim')})")

    def _stale_request_code(self, seq: str, body: str, hold: bool) -> str:
        req = self.skill_path("req.il")
        lines = [f'ccBridgeSeq = "{seq}"', "or( errset( setq( ccBridgeRaw progn(", body,
                 ")) t) setq( ccBridgeRaw 'ccBridgeReqError))"]
        writes = "\n".join('    fprintf(ccbT_w7 "%%s\\n" "%s")' % ln.replace('"', '\\"')
                           for ln in lines)
        hold_code = ""
        if hold:
            hold_code = (
                f'ccbT_lk = infile("{req}")\n'
                "defun( ccbTCloseLk (w i e) when( ccbT_lk close(ccbT_lk) ccbT_lk = nil) t)\n"
                "ccbT_tid2 = axlUIWTimerAdd(nil 5000 t 'ccbTCloseLk)\n")
        return (
            f'ccbT_w7 = outfile("{req}" "w")\n'
            f"{writes}\n"
            "close(ccbT_w7)\n"
            f"{hold_code}"
            f'load("{self.skill}")\n'
            "list(ccBridgeSeq ccBridgeTimerId)")

    def step_L7(self) -> bool:
        """A stale req.il found at load is never run, deletable or locked."""
        a = self.ev(self._stale_request_code("stale1", "ccbT_s1 = t", hold=False))
        time.sleep(3)
        s1 = self.ev("boundp('ccbT_s1)")
        ok_a = a["status"] == "ok" and s1["result"] == "nil" \
            and not os.path.exists(self.path("req.il"))
        b = self.ev(self._stale_request_code("stale2", "ccbT_s2 = t", hold=True))
        st_yes = self.wait_state(lambda s: s.get("stale_pending") == "yes", 4)
        pending = st_yes.get("stale_pending")
        st_no = self.wait_state(lambda s: s.get("stale_pending") == "no", 20)
        time.sleep(15)
        s2 = self.ev("boundp('ccbT_s2)")
        ok_b = b["status"] == "ok" and pending == "yes" and st_no.get("stale_pending") == "no" \
            and s2["result"] == "nil"
        return self.report("L7", ok_a and ok_b,
                           f"(a) reply {a['status']}, ccbT_s1 bound {s1['result']}; (b) reply "
                           f"{b['status']}, stale_pending {pending} -> "
                           f"{st_no.get('stale_pending')} ({st_no.get('reason')}), ccbT_s2 "
                           f"bound {s2['result']}")

    def step_L9(self) -> bool:
        """Unwatched poller: NOT RUN, 'stopped', never 'not loaded'; re-armed later."""
        first = self.ev("defun( ccbTRearm (w i e) ccBridgeWatch() t)\n"
                        "ccBridgeUnwatch()\n"
                        "ccbT_tid4 = axlUIWTimerAdd(nil 20000 t 'ccbTRearm)\n"
                        "t")
        msg = ""
        try:
            self.ev("ccbT_w = t", timeout=5, send=False)
        except ae.BridgeError as exc:
            msg = str(exc)
        req_left = os.path.exists(self.path("req.il"))
        time.sleep(25)
        ping = self.ping()
        w = self.ev("boundp('ccbT_w)")
        ok = (first["status"] == "ok" and msg.startswith("NOT RUN:") and "stopped" in msg
              and "not loaded" not in msg and not req_left and ping["status"] == "ok"
              and w["result"] == "nil")
        return self.report("L9", ok, f"verdict {msg.splitlines()[0] if msg else '(none)'!r}, "
                           f"req.il left {req_left}, ping after re-arm {ping['status']}, "
                           f"ccbT_w bound {w['result']}")

    def step_L10(self) -> bool:
        """A request longer than the timeout: CLAIMED, NO REPLY; the late reply is never misread."""
        has = self.ev("if(getd('ipcSleep) t nil)")
        if has["result"] != "t":
            return self.report("L10", False, "ipcSleep is not defined in this session")
        msg = ""
        try:
            self.ev("ipcSleep(12) t", timeout=5)
        except ae.BridgeError as exc:
            msg = str(exc)
        first = msg.splitlines()[0] if msg else ""
        m = re.search(r"run-(\d+-\d+)\.il", first)
        out_seen = bool(m) and "run-%s.out present" % m.group(1) in first
        slow = re.search(r"seq (\S+)", first)
        time.sleep(15)
        ping = self.ping()
        ok = first.startswith("CLAIMED, NO REPLY:") and out_seen and ping["status"] == "ok" \
            and slow is not None and ping["seq"] != slow.group(1)
        return self.report("L10", ok, f"verdict {first!r}, ping {ping['status']} seq {ping['seq']}")

    def step_L11(self) -> bool:
        """An orphan req.il held by another process: NOT SENT, counter unchanged."""
        seq = "L11-" + secrets.token_hex(4)
        before = ae.read_counter(self.iodir)
        ready = threading.Event()

        def hold():
            with open(self.path("req.il"), "w", encoding="utf-8", newline="\n") as fh:
                fh.write(self.raw_request(seq, "t"))
                fh.flush()
                ready.set()
                time.sleep(30)

        t = threading.Thread(target=hold, daemon=True)
        t.start()
        ready.wait(10)
        t0 = time.time()
        msg = ""
        try:
            self.ping(timeout=10)
        except ae.BridgeError as exc:
            msg = str(exc)
        took = time.time() - t0
        after = ae.read_counter(self.iodir)
        t.join(40)
        st = self.wait_state(lambda s: s.get("last_seq") == seq, 15)
        ping = self.ping()
        ok = (msg.startswith("NOT SENT:") and took < 3.5 and f"pid {os.getpid()}" in msg
              and before == after and st.get("last_seq") == seq and ping["status"] == "ok")
        return self.report("L11", ok, f"verdict {msg.splitlines()[0] if msg else '(none)'!r} in "
                           f"{took:.1f}s, counter {before}->{after}, held file later claimed "
                           f"{st.get('last_seq') == seq}, ping {ping['status']}")

    def step_L12(self) -> bool:
        """Two client processes x 15 requests: every reply matched to its own seq."""
        self.ev("ccbT_n = 0")
        ctx = multiprocessing.get_context("spawn")
        with concurrent.futures.ProcessPoolExecutor(2, mp_context=ctx) as pool:
            futs = [pool.submit(_worker, self.iodir, self.guard, self.send, 15)
                    for _ in range(2)]
            results = [f.result(timeout=600) for f in futs]
        flat = [r for rs in results for r in rs]
        ok_all = all(status == "ok" for _, status, _ in flat)
        seqs = [s for s, _, _ in flat]
        final = self.ev("ccbT_n")
        increasing = all([int(s.split("-")[0]) for s, _, _ in rs] ==
                         sorted(int(s.split("-")[0]) for s, _, _ in rs) for rs in results)
        ok = (len(flat) == 30 and ok_all and len(set(seqs)) == 30 and increasing
              and final["result"] == "30")
        return self.report("L12", ok, f"{len(flat)} replies, all ok {ok_all}, unique seqs "
                           f"{len(set(seqs))}, increasing {increasing}, ccbT_n {final['result']}")

    def step_L13(self) -> bool:
        """resp.txt taken by a directory: CLAIMED, NO REPLY; recovers afterwards."""
        d = self.path("resp.txt")
        os.mkdir(d)
        msg = ""
        try:
            self.ping(timeout=8)
        except ae.BridgeError as exc:
            msg = str(exc)
        finally:
            shutil.rmtree(d, ignore_errors=True)
        seq = re.search(r"seq (\S+)", msg.splitlines()[0]) if msg else None
        st = self.state()
        ping = self.ping()
        ok = msg.startswith("CLAIMED, NO REPLY:") and seq is not None \
            and st.get("last_seq") == seq.group(1) and ping["status"] == "ok"
        return self.report("L13", ok, f"verdict {msg.splitlines()[0] if msg else '(none)'!r}, "
                           f"state last_seq {st.get('last_seq')}, ping after {ping['status']}")

    def step_L14(self) -> bool:
        """Reload v2 over v2 through the bridge: timer and seq survive, sweep runs."""
        for name in ("run-1-1.il", "run-1-1.out", "run-1-2.il"):
            with open(self.path(name), "w") as fh:
                fh.write("; ccbridge live test fixture, never loaded\n")
        held = open(self.path("run-1-2.il"), "rb")
        try:
            res = self.ev(f'ccbT_a = ccBridgeTimerId load("{self.skill}") '
                          "list(eq(ccbT_a ccBridgeTimerId) ccBridgeSeq)")
            swept = not os.path.exists(self.path("run-1-1.il")) and \
                not os.path.exists(self.path("run-1-1.out"))
            st = self.wait_state(lambda s: s.get("graves", 0) >= 1, 15)
            graves_held = st.get("graves")
        finally:
            held.close()
        st = self.wait_state(lambda s: s.get("graves", 1) == 0, 25)
        gone = not os.path.exists(self.path("run-1-2.il"))
        s1 = self.wait_state(lambda s: s.get("reason") == "tick", 15)
        t1 = time.time()
        time.sleep(21)
        s2 = self.state()
        rate = (s2.get("tick", 0) - s1.get("tick", 0)) / max(1.0, time.time() - t1)
        ok = (res["result"] == f'(t "{res["seq"]}")' and swept and (graves_held or 0) >= 1
              and gone and 0.5 < rate < 2.0)
        return self.report("L14", ok, f"result {res['result']}, run-1-1.* swept {swept}, "
                           f"run-1-2.il graves {graves_held} then gone {gone}, tick rate "
                           f"{rate:.2f}/s")

    def step_Lscope(self) -> bool:
        """Request code assigns ccBridgeRun's local names (old and ccb2_) to a canary in the
        IO dir: the canary survives and its content never reaches OUTPUT."""
        name = f"ccbT-canary-{secrets.token_hex(4)}.txt"
        canary = self.path(name)
        content = f"ccbT canary {secrets.token_hex(8)}"
        with open(canary, "w", encoding="ascii") as fh:
            fh.write(content)
        target = self.skill_path(name)
        res = {}
        survived = False
        try:
            res = self.ev(f'_run = "{target}" _out = "{target}" '
                          f'ccb2_run = "{target}" ccb2_out = "{target}" t')
            if os.path.exists(canary):
                with open(canary, encoding="ascii") as fh:
                    survived = fh.read() == content
        finally:
            try:
                os.remove(canary)
            except OSError:
                pass
        # The guard refuses to bury the canary, so this claim's own run-* files stay
        # behind (a later startup sweep would take them). They are this step's
        # leftovers: report, then remove them.
        tok = res.get("claim", "")
        left = []
        if re.match(r"^\d+-\d+$", tok):
            for leftover in (f"run-{tok}.il", f"run-{tok}.out"):
                if os.path.exists(self.path(leftover)):
                    left.append(leftover)
                    try:
                        os.remove(self.path(leftover))
                    except OSError:
                        pass
        leaked = content in res.get("output", "")
        ok = res.get("status") == "ok" and survived and not leaked
        return self.report("L-scope", ok, f"status {res.get('status')}, canary survived "
                           f"{survived}, canary text in OUTPUT {leaked}, claim {tok or '?'}, "
                           f"left behind (removed by the harness) {left}")


    def step_Ldesign(self) -> bool:
        """design: two spellings of the open design run, two other designs do not."""
        full = probe_drawing(self.iodir, self.send)
        name = drawing_base(full)
        self.ev("ccbT_n = 0")
        cases = [(name.swapcase(), True), (full.swapcase().replace("/", "\\"), True),
                 ("not_" + name, False), ("C:/temp/ccbT_elsewhere/" + name, False)]
        bad, expected = [], 0
        for design, runs in cases:
            msg = ""
            try:
                self.ev(COUNTER_CODE, design=design)
            except ae.BridgeError as exc:
                msg = str(exc)
            expected += runs
            count = self.ev("ccbT_n")["result"]
            if count != str(expected) or (not runs and not (msg.startswith("NOT RUN:")
                                                            and full in msg)):
                bad.append(f"{design}: count {count}, expected {expected}, {msg[:200]!r}")
        return self.report("L-design", not bad, f"open design {full}, problems {bad}")

    # ------------------------------------------------- phase l3, two Allegro
    def ask(self, text: str) -> None:
        print(f"TO DO: {text}", flush=True)

    def wait_owner(self, pred, seconds: float) -> list[int]:
        """The pids holding owner.lock once pred(pids) is true, else the last ones."""
        end = time.time() + seconds
        while True:
            pids = owner_pids(self.iodir)
            if pred(pids) or time.time() >= end:
                return pids
            time.sleep(1)

    @staticmethod
    def running() -> set[int]:
        return {p["pid"] for p in bridge_io.running_allegro() or []}

    def step_L15(self) -> bool:
        """20 requests: all in the owner, none in the second Allegro."""
        self.ev("ccbT_n = 0")
        token = bridge_io.read_owner(self.iodir)["token"]
        results = [self.ev(COUNTER_CODE) for _ in range(20)]
        # One counter that grows by one each time lives in one session only.
        counts = [r["result"] for r in results]
        sessions = {r["claim"].split("-")[0] for r in results}
        pids = owner_pids(self.iodir)
        ok = (counts == [str(n) for n in range(1, 21)] and sessions == {token.split("-")[0]}
              and pids == [self.args.pid])
        return self.report("L15", ok, f"counts {counts[0]}..{counts[-1]}, claim sessions "
                           f"{sorted(sessions)}, owner token {token}, owner pid {pids}")

    def step_L16(self) -> bool:
        """The owner closes: nobody runs requests until ccbridgewatch in the other one."""
        self.ask(f"close Allegro pid {self.args.pid} (the owner). Leave pid {self.args.pid2} alone.")
        end = time.time() + 600
        while self.args.pid in self.running():
            if time.time() > end:
                return self.report("L16", False, f"pid {self.args.pid} is still running")
            time.sleep(2)
        time.sleep(65)                # longer than the retry a refused load makes
        msg = ""
        try:
            self.ping(timeout=5)
        except ae.BridgeError as exc:
            msg = str(exc)
        self.ask(f"type ccbridgewatch in Allegro pid {self.args.pid2}.")
        pids = self.wait_owner(lambda p: p == [self.args.pid2], 600)
        ping = self.ping() if pids == [self.args.pid2] else {"status": "(no owner)"}
        ok = msg.startswith("NOT RUN:") and ping["status"] == "ok"
        return self.report("L16", ok, f"verdict without an owner "
                           f"{msg.splitlines()[0] if msg else '(none)'!r}, owner after "
                           f"ccbridgewatch {pids}, ping {ping['status']}")

    def step_L17(self) -> bool:
        """Quick restart: a new Allegro refused at load takes over by itself."""
        old = self.args.pid2
        self.ask(f"start a new Allegro (enable marker present) and close pid {old} within "
                 "about 5 s after the new one has loaded ccbridge.il; later than that it "
                 "sees the old one's heartbeat and stays unarmed. Do not type ccbridgewatch.")
        both = False
        end = time.time() + 600
        while old in (now := self.running()) and time.time() < end:
            both = both or len(now) > 1
            time.sleep(0.5)
        gone = time.time()
        pids = self.wait_owner(lambda p: len(p) == 1 and p[0] != old, 60)
        took = time.time() - gone
        fresh = len(pids) == 1 and pids[0] != old
        ping = self.ping() if fresh else {"status": "(no owner)"}
        return self.report("L17", both and fresh and ping["status"] == "ok",
                           f"both seen running {both}, owner {pids} {took:.0f}s after pid "
                           f"{old} ended, ping {ping['status']}. The new session's console must "
                           "show the 'another Allegro owns' line first; check it by eye")


def _worker(iodir: str, guard: str, send: bool, n: int) -> list:
    out = []
    for _ in range(n):
        try:
            res = ae.evaluate(guard + COUNTER_CODE, iodir=iodir, timeout=30, send=send)
            out.append((res["seq"], res["status"], res["result"]))
        except ae.BridgeError as exc:
            out.append(("", "bridge-error", str(exc)[:300]))
        time.sleep(random.uniform(0, 0.2))
    return out


STEPS = {
    "V1-A": "step_V1A", "L1": "step_L1", "L3": "step_L3", "L4": "step_L4",
    "L5": "step_L5", "L6": "step_L6", "L7": "step_L7", "L9": "step_L9",
    "L10": "step_L10", "L11": "step_L11", "L12": "step_L12", "L13": "step_L13",
    "L14": "step_L14", "L-scope": "step_Lscope", "L-design": "step_Ldesign",
    "L15": "step_L15", "L16": "step_L16", "L17": "step_L17",
}
PHASES = {
    "l1": ["V1-A"],
    "l2": ["L1", "L3", "L4", "L5", "L6", "L7", "L9", "L10", "L11", "L12", "L13", "L14",
           "L-scope", "L-design"],
    "l3": ["L15", "L16", "L17"],
}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="ccbridge v2 live acceptance (never offline)")
    ap.add_argument("--live", action="store_true", help="required: this talks to Allegro")
    ap.add_argument("--pid", type=int, help="required: pid of the one allegro.exe under test")
    ap.add_argument("--pid2", type=int, help="phase l3: pid of the second allegro.exe, the one "
                    "that does not own the IO directory")
    ap.add_argument("--drawing", help="required: drawing name the session must report")
    ap.add_argument("--phase", choices=sorted(PHASES), default="l2")
    ap.add_argument("--steps", help="comma list of steps instead of a phase: "
                    + ",".join(STEPS))
    ap.add_argument("--iodir", default=ae.IO_DIR)
    ap.add_argument("--skill", default=DEFAULT_SKILL, help="deployed ccbridge.il (L7, L14)")
    ap.add_argument("--send", action="store_true", help="also trigger through sendcmd")
    args = ap.parse_args(argv)

    if not (args.live and args.pid and args.drawing):
        print("REFUSED: --live, --pid and --drawing are all required", file=sys.stderr)
        return 2
    if not SAFE_NAME.match(args.drawing):
        print("REFUSED: --drawing must match [A-Za-z0-9_.-]{1,64}", file=sys.stderr)
        return 2
    if os.environ.get(bridge_io.TEST_ENV) == "1":
        print("REFUSED: CCBRIDGE_TEST=1 is set", file=sys.stderr)
        return 2
    steps = args.steps.split(",") if args.steps else PHASES[args.phase]
    unknown = [s for s in steps if s not in STEPS]
    if unknown:
        print(f"REFUSED: unknown steps {unknown}", file=sys.stderr)
        return 2

    if any(s in PROCESSES for s in steps) and (not args.pid2 or args.pid2 == args.pid):
        print("REFUSED: phase l3 needs --pid2, the second allegro.exe", file=sys.stderr)
        return 2

    live = Live(args)
    for step in steps:
        try:
            r0_gate(args, step)
        except (Refused, ae.BridgeError) as exc:
            print(f"REFUSED before {step}: {exc}", file=sys.stderr)
            break
        try:
            getattr(live, STEPS[step])()
        except ae.BridgeError as exc:
            live.report(step, False, f"unexpected bridge error: {str(exc)[:400]}")
    passed = sum(ok for _, ok, _ in live.results)
    print(f"{passed}/{len(steps)} steps passed")
    return 0 if passed == len(steps) else 1


if __name__ == "__main__":
    raise SystemExit(main())
