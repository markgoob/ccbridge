"""A stand-in for the SKILL side of ccbridge, for offline tests.

FakeAllegro is a thread that polls a temporary IO directory the way the
ccbridge.il poller does. It never starts Allegro and never runs SKILL; it
understands a tiny request language instead (the caller's code, lines 3.. of
the wrapped request):

    count          increment a counter; result ("<seq it ran as>" <n>)
    error          raise, as an undefined function would
    sleep:N        take N seconds (the request stays claimed / busy)
    print:TEXT     print TEXT to the output capture
    hold_claimed   after answering, keep the claimed file open (a child
                   process that inherited it); release with release_holds()
    unwatch        run ccbridgeunwatch from inside the request
    unwatch+watch  the same, then ccbridgewatch before the request ends
    #.count        increment the counter when the text is read; result t
    nest           while running, overwrite the global seq, the way a nested
                   request loaded in the same session would
    anything else  result ("pong" "FAKE") if it mentions pong, else t

mode="v1" follows ccbridge.il v1: load req.il in place, delete it, respond,
and stop polling when the delete failed. mode="v2" follows ccbridge.il v2:
claim by rename to run-<session>-<n>.il, parse the seq from line 1 of the
claimed file into a local (validated as the real SKILL does), write
poller.state on claim and on every transition, answer with exactly that seq plus the bridge /
claim / capture lines, then bury: delete, gc() once (closes leaked handles),
retry, else keep the file on a retry list swept every 15 ticks. A v2 poller
never stops by itself and never clears busy by itself. A successful claim
clears last_error; the done and claim-failed states say busy: no.

v2 also follows ccbridge.il's ownership rule on real files with a really held
handle (class Ownership): only the fake that holds owner.lock open looks at
req.il or writes poller.state. start() behaves like loading ccbridge.il with
the enable marker when armed is True, and like loading it without the marker
when armed is False. owner=False gives the rule before that, where every armed
session claims whatever it sees. watch(), unwatch() and trigger() stand for
ccbridgewatch, ccbridgeunwatch and a sendcmd-triggered ccBridgeExec.

A request that names a design is compared with the attribute `drawing` first, and
on a mismatch the rest of the file is never read, like an error raised out of
load().

Like the real SKILL, both modes write resp.txt, resp.done and poller.state
with CR LF line ends (SKILL_NEWLINE).

Fault injection (attributes, set before or while running):
    armed                 False: the poller does nothing (stopped / never armed)
    block_posts           True: the poller sees req.il but the posted command
                          never runs (modal dialog); posted_ticks grows
    leak_on_error         True: a request that raises out of load() (legacy
                          wrapper) leaves its file open until gc()
    hold_req_on_delete    seconds: v1 only; something holds req.il when v1
                          deletes it, and lets go after that many seconds
    claim_delay           seconds to wait after seeing req.il before claiming
    respond_delay         seconds between finishing and answering
    resp_blocked          True: resp.txt cannot be written (no answer at all)
"""

from __future__ import annotations

import os
import re
import threading
import time

SEQ_OK = re.compile(r"^[0-9A-Za-z-]{1,40}$")
# SKILL's outfile writes CR LF on Windows (measured on 17.4, v1 and v2 alike),
# so every file this fake writes on the SKILL side does too.
SKILL_NEWLINE = "\r\n"
V2_LINE2 = "or( errset( setq( ccBridgeRaw progn("
LEGACY_LINE2 = "ccBridgeRaw = progn("
# The design check wrap() puts on line 2 when the request names a design.
DESIGN_CHECK = re.compile(
    r'unless\( equal\(lowerCase\(or\((rindex\(axlGetDrawingName\(\) "/"\)|axlGetDrawingName\(\))'
    r' ""\)\) "([^"]*)"\) error\("([^"]*) %L" axlGetDrawingName\(\)\)\)')


class _Raised(Exception):
    pass


class Ownership:
    """ccBridgeOwn / ccBridgeOwns / ccBridgeRelease, step by step on real files.

    open() does not share delete access, like SKILL's infile, so nobody can
    delete or rename owner.lock while the port is open.
    """

    def __init__(self, iodir: str, session: str):
        self.iodir = iodir
        self.session = session
        self.port = None
        self.token = ""

    def path(self, name: str) -> str:
        return os.path.join(self.iodir, name)

    def owns(self) -> bool:
        return self.port is not None and not self.port.closed

    def own(self) -> bool:
        if self.owns():
            return True
        self.port = None
        token = self._reserve()
        if token is None:
            return False
        try:
            return self._own_as(token)
        except OSError:
            return False
        finally:
            for remove, name in ((os.remove, f"owner-{token}.tmp"), (os.rmdir, f"own-{token}")):
                try:
                    remove(self.path(name))
                except OSError:
                    pass

    def _reserve(self):
        for n in range(1, 1000):
            token = f"{self.session}-{n}"
            try:
                os.mkdir(self.path(f"own-{token}"))
                return token
            except OSError:
                pass
        return None

    def _own_as(self, token: str) -> bool:
        lock, tmp = self.path("owner.lock"), self.path(f"owner-{token}.tmp")
        if os.path.isfile(lock):
            try:
                os.remove(lock)
            except OSError:
                return False
        with open(tmp, "w", encoding="ascii", newline=SKILL_NEWLINE) as fh:
            fh.write(token + "\n")
        os.rename(tmp, lock)                # raises when the target exists
        port = open(lock, encoding="ascii")
        if port.readline() != token + "\n":
            port.close()
            return False
        self.port, self.token = port, token
        return True

    def close(self) -> None:
        """What Windows does when the process ends: the file stays, unheld."""
        if self.port is not None:
            self.port.close()
        self.port, self.token = None, ""

    def release(self) -> None:
        if self.owns():
            self.close()
            try:
                os.remove(self.path("owner.lock"))
            except OSError:
                pass
        self.close()


def write_state_file(iodir: str, **fields) -> str:
    """A synthetic poller.state in the v2 format; returns its path."""
    base = {
        "bridge": "2", "session": str(int(time.time())), "reason": "tick",
        "time": time.strftime("%b %d %H:%M:%S %Y"), "armed": "yes", "tick": "15",
        "busy": "no", "busy_ticks": "0", "busy_since": "0", "posted_ticks": "0",
        "claim_fails": "0", "graves": "0", "stale_pending": "no",
        "last_claim": "", "last_seq": "", "last_error": "",
    }
    base.update({k: str(v) for k, v in fields.items()})
    path = os.path.join(iodir, "poller.state")
    lines = ["CCBRIDGE-STATE/1"] + [f"{k}: {v}" for k, v in base.items()] + ["end: ok"]
    with open(path, "w", encoding="ascii", errors="replace", newline=SKILL_NEWLINE) as fh:
        fh.write("\n".join(lines) + "\n")
    return path


class FakeAllegro(threading.Thread):
    def __init__(self, iodir: str, mode: str = "v2", tick: float = 0.05,
                 armed: bool = True, session: str | None = None, owner: bool = True,
                 retry: float = 0.1):
        super().__init__(daemon=True)
        assert mode in ("v1", "v2")
        self.iodir = iodir
        self.mode = mode
        self.tick_s = tick
        self.armed = armed
        self.drawing = "C:/x/Board_A.brd"           # axlGetDrawingName()
        self.session = session or str(int(time.time()))
        self.own = Ownership(iodir, self.session) if owner and mode == "v2" else None
        self.may_acquire = True                     # ccBridgeMayAcquire
        self.release_pending = False
        self.retry_s = retry                        # 3 s in ccbridge.il
        self.retry_left = 0
        self.retry_base = None
        self.stale_time = None
        self._retry_at = 0.0
        self._halt = threading.Event()
        self.lock = threading.Lock()
        # SKILL-side state
        self.counter = 0
        self.global_seq = "0"
        self.busy = False
        self.tick = 0
        self.count = 0
        self.posted_ticks = 0
        self.claim_fails = 0
        self.graves: list[str] = []
        self.last_claim = ""
        self.last_seq = ""
        self.last_error = ""
        self.executed: list[tuple[str, str]] = []   # (seq as run, code)
        self.responses: list[str] = []              # seqs answered
        self.messages: list[str] = []               # console lines
        # faults
        self.block_posts = False
        self.leak_on_error = False
        self.hold_req_on_delete = 0.0
        self.claim_delay = 0.0
        self.respond_delay = 0.0
        self.resp_blocked = False
        self._leaked: list = []                     # handles gc() would close
        self._holds: list = []                      # handles only release_holds() closes

    # ------------------------------------------------------------ lifecycle
    def path(self, name: str) -> str:
        return os.path.join(self.iodir, name)

    def start(self) -> None:
        if self.own and self.armed:
            with self.lock:
                self._load()
        super().start()

    def stop(self) -> None:
        self._halt.set()
        if self.ident is not None:
            self.join(timeout=10)
        self.gc()
        self.release_holds()
        if self.own:
            self.own.close()

    # ------------------------------------------------------------ ownership
    def _load(self) -> None:
        """The load-time block, with the enable marker present."""
        self.may_acquire = False
        if self.own.own():
            self._takeover()
            self.armed = True
            self.write_state("armed")
        else:
            self._refused()
            self.retry_left = 20
            self.retry_base = self._state_time()
            self._retry_at = time.monotonic() + self.retry_s

    def _takeover(self) -> None:
        for name in os.listdir(self.iodir):
            if re.match(r"^run-\d+-\d+\.(il|out)$", name) or name == "out.tmp":
                self._bury(self.path(name))
        req = self.path("req.il")
        if os.path.isfile(req):
            try:
                os.remove(req)
            except OSError:
                self.stale_time = os.path.getmtime(req)
                self.write_state("stale-pending")

    def _refused(self) -> None:
        self.armed = False
        self.may_acquire = False
        self.messages.append("ccbridge: another Allegro owns the bridge directory")

    def _state_time(self):
        try:
            return os.path.getmtime(self.path("poller.state"))
        except OSError:
            return None

    def _retry_tick(self) -> None:
        if not self.retry_left or time.monotonic() < self._retry_at:
            return
        self._retry_at = time.monotonic() + self.retry_s
        self.retry_left -= 1
        if self._state_time() != self.retry_base:
            self.retry_left = 0
            self.messages.append("ccbridge: the owner is alive")
            return
        lock = self.path("owner.lock")
        try:
            os.remove(lock)
        except OSError:
            pass
        if not os.path.isfile(lock):
            self.retry_left = 0
            self._watch()
        elif not self.retry_left:
            self.messages.append("ccbridge: gave up waiting")

    def _watch(self) -> bool:
        self.release_pending = False
        if not self.own.owns():
            if not self.own.own():
                self._refused()
                return False
            self._takeover()
        self.retry_left = 0
        self.armed = True
        self.write_state("armed")
        return True

    def _unwatch(self) -> None:
        self.retry_left = 0
        self.armed = False
        self.may_acquire = False
        if self.busy:
            self.release_pending = self.own.owns()
        else:
            self._finish_release()

    def _finish_release(self) -> None:
        self.release_pending = False
        self.write_state("stopped")
        self.own.release()

    def watch(self) -> bool:
        with self.lock:
            return self._watch()

    def unwatch(self) -> None:
        with self.lock:
            self._unwatch()

    def trigger(self) -> None:
        with self.lock:
            self._exec_v2()

    def release_holds(self) -> None:
        while self._holds:
            try:
                self._holds.pop().close()
            except OSError:
                pass

    def gc(self) -> None:
        """What SKILL's gc() does to a port an aborted load() leaked."""
        while self._leaked:
            try:
                self._leaked.pop().close()
            except OSError:
                pass

    def run(self) -> None:
        while not self._halt.is_set():
            try:
                with self.lock:
                    self._tick()
            except Exception as exc:                        # noqa: BLE001
                self.messages.append(f"fake internal error: {exc!r}")
            self._halt.wait(self.tick_s)

    # ------------------------------------------------------------ poller
    def _tick(self) -> None:
        if self.own:
            self._retry_tick()
        if not self.armed:
            return
        if self.mode == "v1":
            if os.path.isfile(self.path("req.il")) and not self.busy:
                self._exec_v1()
            return
        if self.own and not self.own.owns() and not self.may_acquire:
            self.armed = False                      # request code closed the port
            self.messages.append("ccbridge: no longer the owner")
            return
        self.tick += 1
        if self.tick % 15 == 0:
            self._sweep_graves()
            self.write_state("tick")
        if self.busy:
            return
        if not os.path.isfile(self.path("req.il")):
            self.posted_ticks = 0
            return
        if self.block_posts:
            self.posted_ticks += 1
            return
        self._exec_v2()

    # ------------------------------------------------------------ execution
    def _run_code(self, lines: list[str]) -> tuple[str, str, bool]:
        """Returns (output, result, raised). Line 1 sets the global seq."""
        m = re.match(r'^ccBridgeSeq = "(.*)"$', lines[0]) if lines else None
        if m:
            self.global_seq = m.group(1)
        check = DESIGN_CHECK.match(lines[1]) if len(lines) > 1 else None
        if check:
            compared, wanted, tag = check.groups()
            opened = self.drawing.lower()
            if compared.startswith("rindex"):
                opened = opened[opened.rfind("/"):]
            # load() reads every form that starts on a line before it evaluates
            # the first one (measured on 17.4). A form that starts next to the
            # check is therefore read to its end, whatever the check says.
            beside = lines[1][check.end():].strip()
            if opened != wanted:                    # error() leaves load() at line 2
                if beside:
                    self._read_time("\n".join([beside, *lines[2:]]))
                return (f'*Error* {tag} "{self.drawing}"\n*Error* load: error while loading '
                        'file - "run.il" at line 2'), "", True
        lines = self._plain(lines)
        self._read_time("\n".join(lines[1:]))
        wrapper = lines[1] if len(lines) > 1 else ""
        body = self._body(lines)
        out = []
        try:
            result = self._interpret(body, out)
        except _Raised as exc:
            out.append(f"*Error* eval: undefined function - {exc}")
            if wrapper == V2_LINE2:
                return "\n".join(out), "ccBridgeReqError", False
            return "\n".join(out), "", True
        return "\n".join(out), result, False

    def _read_time(self, text: str) -> None:
        """#.count is evaluated while the text is read, not when it runs."""
        self.counter += text.count("#.count")

    @staticmethod
    def _plain(lines: list[str]) -> list[str]:
        """The lines of the same request without its design check."""
        check = DESIGN_CHECK.match(lines[1]) if len(lines) > 1 else None
        if not check:
            return lines
        beside = lines[1][check.end():].strip()
        if beside:
            return [lines[0], beside, *lines[2:]]
        head, _, first = lines[2].partition("progn(")
        return [lines[0], head + "progn(", first, *lines[3:]]

    @classmethod
    def _body(cls, lines: list[str]) -> str:
        """The caller's code: line 3 up to the wrapper's closing line."""
        ls = cls._plain(lines)[:]
        while ls and ls[-1] == "":
            ls.pop()
        return "\n".join(ls[2:-1]).strip() if len(ls) > 3 else ""

    def _interpret(self, body: str, out: list) -> str:
        if body == "count":
            self.counter += 1
            return f'("{self.global_seq}" {self.counter})'
        if body == "error":
            raise _Raised("firstN")
        if body.startswith("sleep:"):
            time.sleep(float(body.split(":", 1)[1]))
            return "t"
        if body.startswith("print:"):
            out.append(body.split(":", 1)[1])
            return "t"
        if body in ("unwatch", "unwatch+watch"):
            self._unwatch()
            if body.endswith("+watch"):
                self._watch()
            return "t"
        if body == "nest":
            self.global_seq = "nested-9"
            return "t"
        if body == "hold_claimed":
            return "t"
        if "pong" in body:
            return '("pong" "FAKE")'
        return "t"

    def _respond(self, seq: str, status: str, output: str, result: str,
                 claim: str | None = None, capture: str = "yes") -> None:
        if self.respond_delay:
            time.sleep(self.respond_delay)
        if self.resp_blocked:
            self.messages.append("ccbridge: could not write resp.txt")
            return
        head = ["CCBRIDGE/1", f"seq: {seq}", f"status: {status}"]
        if claim is not None:
            head += ["bridge: 2", f"claim: {claim}", f"capture: {capture}"]
        text = "\n".join(head) + "\n---OUTPUT---\n" + output + "\n---RESULT---\n" + result + "\n---END---\n"
        with open(self.path("resp.txt"), "w", encoding="utf-8", newline=SKILL_NEWLINE) as fh:
            fh.write(text)
        with open(self.path("resp.done"), "w", encoding="ascii", newline=SKILL_NEWLINE) as fh:
            fh.write(seq + "\n")
        self.responses.append(seq)

    def _exec_v1(self) -> None:
        req = self.path("req.il")
        self.busy = True
        self.global_seq = "unknown"
        with open(self.path("out.tmp"), "w", encoding="utf-8") as out_fh:
            fh = open(req, "r", encoding="utf-8", newline="")     # load() holds it
            lines = fh.read().split("\n")
            output, result, raised = self._run_code(lines)
            out_fh.write(output)
            if raised and self.leak_on_error:
                self._leaked.append(fh)
            else:
                fh.close()
        self.executed.append((self.global_seq, self._body(lines)))
        if self.hold_req_on_delete:
            holder = open(req, "rb")
            timer = threading.Timer(self.hold_req_on_delete, holder.close)
            timer.daemon = True
            timer.start()
        try:
            os.remove(req)
        except OSError:
            pass
        status = "error" if raised else "ok"
        self._respond(self.global_seq, status, output,
                      "see OUTPUT section" if raised else result)
        try:
            os.remove(self.path("out.tmp"))
        except OSError:
            pass
        self.busy = False
        if os.path.isfile(req):
            self.armed = False
            self.messages.append("ccbridge: req.il could not be deleted -- polling stopped")

    def _read_seq(self, run: str):
        """Seq from line 1 of the claimed file, textually."""
        try:
            with open(run, "r", encoding="utf-8", errors="replace") as fh:
                first = fh.readline()
        except OSError:
            return None
        if not first.startswith('ccBridgeSeq = "'):
            return None
        parts = first.split('"')
        if len(parts) < 2:
            return "invalid"
        return parts[1] if SEQ_OK.match(parts[1]) else "invalid"

    def _claim(self, req: str, run: str) -> bool:
        try:
            os.rename(req, run)
            return True
        except FileNotFoundError:
            self.last_error = "req.il vanished before it could be claimed"
        except OSError as exc:
            self.last_error = f'("renameFile" 0 t nil ("*Error* renameFile: permission denied (winerror {getattr(exc, 'winerror', None)})"))'
        self.claim_fails += 1
        if self.claim_fails == 1 or self.claim_fails % 100 == 0:
            self.messages.append("ccbridge: req.il could not be claimed")
            self.write_state("claim-failed")
        return False

    def _exec_v2(self) -> None:
        if self.claim_delay:
            time.sleep(self.claim_delay)
        self.posted_ticks = 0
        req = self.path("req.il")
        if self.own and not self.own.owns():
            if not self.may_acquire or not os.path.isfile(req):
                return
            if not self.own.own():
                self._refused()
                return
        if not os.path.isfile(req) or self._is_stale(req):
            return
        self.count += 1
        tok = f"{self.session}-{self.count}"
        run = self.path(f"run-{tok}.il")
        out = self.path(f"run-{tok}.out")
        if not self._claim(req, run):
            return
        self.claim_fails = 0
        self.last_error = ""
        self.busy = True
        seq = self._read_seq(run)
        self.last_claim = tok
        self.last_seq = seq or "unknown"
        self.write_state("claimed")
        self.global_seq = "unknown"
        fh = open(run, "r", encoding="utf-8", newline="")
        lines = fh.read().split("\n")
        with open(out, "w", encoding="utf-8") as out_fh:
            output, result, raised = self._run_code(lines)
            out_fh.write(output)
        if raised and self.leak_on_error:
            self._leaked.append(fh)
        else:
            fh.close()
        if seq is None:
            seq = self.global_seq if SEQ_OK.match(self.global_seq) else "invalid"
        self.last_seq = seq
        self.executed.append((seq, self._body(lines)))
        status = "error" if raised else "ok"
        self._respond(seq, status, output, "see OUTPUT section" if raised else result,
                      claim=tok)
        if self._body(lines) == "hold_claimed":
            self._holds.append(open(run, "rb"))
        self._bury(run)
        self._bury(out)
        self.busy = False
        self.write_state("done")
        if self.release_pending:
            self._finish_release()

    def _is_stale(self, req: str) -> bool:
        """The req.il a takeover could not delete: dropped when possible, never run."""
        if self.stale_time is None or os.path.getmtime(req) != self.stale_time:
            self.stale_time = None
            return False
        try:
            os.remove(req)
            self.stale_time = None
        except OSError:
            pass
        return True

    def _bury(self, path: str) -> None:
        for attempt in range(2):
            try:
                os.remove(path)
                return
            except FileNotFoundError:
                return
            except OSError:
                if attempt == 0:
                    self.gc()
        if path not in self.graves and len(self.graves) < 200:
            self.graves.append(path)
            self.messages.append(f"ccbridge: could not delete {path}; will retry, polling continues")
            self.write_state("cleanup-pending")

    def _sweep_graves(self) -> None:
        keep = []
        for g in self.graves:
            try:
                os.remove(g)
            except FileNotFoundError:
                pass
            except OSError:
                keep.append(g)
        self.graves = keep

    def write_state(self, reason: str) -> None:
        if self.own and not self.own.owns():
            return
        write_state_file(
            self.iodir, session=self.session, reason=reason,
            armed="yes" if self.armed else "no", tick=self.tick,
            busy="yes" if self.busy else "no", posted_ticks=self.posted_ticks,
            claim_fails=self.claim_fails, graves=len(self.graves),
            last_claim=self.last_claim, last_seq=self.last_seq,
            last_error=self.last_error,
            stale_pending="no" if self.stale_time is None else "yes")
