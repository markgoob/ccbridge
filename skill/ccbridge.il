;=============================================================================
; ccbridge.il - External control bridge for Allegro PCB Editor / APD (v2)
;
; Channel design:
;   outside -> Allegro : the client installs req.il atomically (tmp file plus
;                        rename). allegro_sendcmd.exe (EnumWindows plus
;                        SendMessageW) runs "skill ccBridgeExec()" as a best
;                        effort trigger; the 700 ms timer poller armed by
;                        ccbridgewatch is what guarantees pickup.
;   execution          : req.il is first claimed by renameFile to
;                        run-<session>-<n>.il, then load()ed, errset-protected
;   Allegro -> outside : plain text response file + .done marker, plus the
;                        poller.state heartbeat file
;
; IO directory        : <USERPROFILE>/.ccbridge/<COMPUTERNAME>, private to one
;                        user on one machine. Whoever can write it can run
;                        SKILL in this session. The Python client builds the
;                        same path (bridge_io.default_iodir).
; Owner               : when several Allegro load this file, exactly one owns
;                        the directory: the one that holds owner.lock open.
;                        Only the owner looks at req.il, sweeps, or writes
;                        poller.state. See ccBridgeOwn.
;
; Why files and not ipc*: Allegro does have the ipc* SKILL family. An earlier
; version of this header said it did not; that was wrong (a live 23.1 session
; had all 16 ipc* functions bound on 2026-08-21, and qtform uses
; ipcBeginProcess on 17.4). ipc* starts a child process from Allegro, and a
; bridge has to reach into Allegro from outside.
;
; Registered Allegro commands:
;   ccbridge        general   mode - query / read, co-exists with other cmds
;   ccbridgex       interactive mode - database modification
;   ccbridgewatch   own the IO directory and start timer polling
;   ccbridgeunwatch stop timer polling and give the IO directory up
;   ccbridgereset   restore poport/errport and clear the busy flag
;
; Protocol, files and verdicts: docs/bridge-v2.md in the ccbridge
; repository. Keep this file pure ASCII with no BOM.
;
; -----------------------------------------------------------------------------
; Change log (newest first. [*] marks a deliberate design decision; without
; the recorded reason it would be "fixed" back.)
; -----------------------------------------------------------------------------
;
; 2026-12-23  One Allegro owns the IO directory; the others stay out of it
;     Two Allegro with one IO directory both claimed requests: measured
;     headless on 17.4, 20 requests were answered 5 by one and 15 by the other,
;     so an edit could land in whichever board was open there.
;     [*] The owner is whoever holds owner.lock open with infile. Another
;       process can then neither delete nor rename the file (measured), and
;       Windows closes the handle when the process ends, however it ends. A
;       time stamp would need a guess about how long a busy Allegro may stay
;       silent, and a wrong guess makes two owners.
;     [*] The token in owner.lock comes from createDir, which only one process
;       can win. The session id alone is not enough: two Allegro that load in
;       the same second get the same session id (measured). The token is read
;       back through the held port, because between renameFile and infile
;       another session may have replaced the file.
;     [*] A new owner discards the req.il it finds. It was sent while somebody
;       else, or nobody, was the owner, so it may be meant for another board;
;       its client times out and can send it again.
;     [*] ccBridgeExec acquires only in a session that has no enable marker,
;       was never refused and never ran ccbridgeunwatch (use through sendcmd
;       alone). allegro_sendcmd picks a window by its title, so a refused
;       session that could acquire this way would take over silently as soon
;       as the owner closes, with another board open.
;     [*] A session refused at load tries again for one minute, because on a
;       restart the old process may still be ending. It stops as soon as
;       poller.state changes: then the owner is alive, and taking over later
;       has to be a decision (ccbridgewatch), not a matter of who waits.
;     [*] ccbridgeunwatch inside a request releases only after that request is
;       answered and its final state is written. Releasing at once would let
;       another session start while this one is still running a request.
;     A ccBridgeExec that finds itself without ownership returns nil and
;     touches nothing. If request code closes the port, the next timer tick
;     stops the poller.
;
; 2026-12-23  The IO directory moves from C:/SPB_Data/ccbridge into the user's
;             profile: <USERPROFILE>/.ccbridge/<COMPUTERNAME>
;     [*] Per user, not a shared folder. Any account that can write req.il runs
;       SKILL as the user of this session, and C:/SPB_Data usually inherits
;       write access for every local account. A user profile does not, so the
;       default is safe without changing any permission.
;     [*] The computer name is part of the path. A roaming profile carries the
;       folder to other machines, and the enable marker in it would then arm a
;       poller on a machine whose user never opted in there.
;     [*] USERPROFILE is used as it is, with mixed slashes (measured on 17.4:
;       every file function used here accepts them). Do not rewrite \ to /
;       byte by byte: 0x5C is also the second byte of some cp950 characters,
;       so that would damage the path of a user with a Chinese account name.
;     [*] Without a usable USERPROFILE and COMPUTERNAME, ccBridgeDir is nil and
;       nothing arms or runs; the same when the directory cannot be created.
;       There is no other directory to fall back to: a shared one would open
;       the hole again, and an empty string would turn req.il into /req.il on
;       the current drive. The commands still register, so typing them is
;       harmless. The profile folder itself is never created here: a new
;       folder under a drive root inherits write access for other accounts.
;
; 2026-09-19  v2: claim by rename before load; never stop polling on a
;             cleanup failure
;     [*] Claim by rename before load. A file that survives cleanup no longer
;       carries the watched name, so the re-run hazard that justified "stop
;       polling" (2026-08-19, second entry) cannot occur. That mechanism is
;       gone; its invariant, never run a request twice, is kept. A claim that
;       fails (renameFile raises: the file is held) or finds nothing
;       (renameFile returns nil) runs nothing and writes no response; the next
;       tick retries.
;     [*] A stale req.il at load is still never executed (the 2026-08-19 rule
;       below). If it cannot be deleted, the poller arms anyway and quarantines
;       that file by its modification time, because an unarmed poller cannot
;       recover on a machine where the file stays locked.
;     [*] ccBridgeUnwatch is called only by the ccbridgeunwatch command. A file
;       that cannot be deleted gets one gc() and a retry (gc closes a port that
;       an aborted load() leaked), then goes on a retry list swept every 15
;       ticks.
;     [*] Every global except ccBridgeDir and ccBridgeVersion is boundp-guarded,
;       so reloading this file cannot reset an in-flight seq, claim or timer.
;       v1 reset ccBridgeTimerId and ccBridgeSeq at every load.
;     [*] The read-write busy flag is never cleared automatically. The timer
;       still fires during axlEnter* and blocking forms, so an automatic clear
;       would start a nested request. ccbridgereset or a restart clears it;
;       poller.state records the tick at which it was set.
;     [*] The timer callback is ccBridgePoll2 and removes its own timer when
;       that timer is not ccBridgeTimerId, so loading v1 over v2 in one
;       session leaves no orphan timer behind.
;     [*] Every local and parameter of the functions that run while request
;       code is on the stack, or after it, starts with ccb2_. SKILL binds
;       prog/let locals dynamically, so a request that assigned _run or _out
;       changed ccBridgeRun's own variables: measured headless on 17.4, a
;       request setting _run and _out to another file got that file copied
;       into OUTPUT and then deleted, and the real run-* files were left
;       behind. Do not shorten these names back.
;     [*] Defence in depth for the same hazard: ccBridgeBury, the startup
;       sweep and the retry-list sweep delete only run-<digits>-<digits>.il or
;       .out directly in ccBridgeDir, or ccBridgePath("out.tmp"), and
;       ccBridgeCopyInto reads only such a .out file. Anything else is refused
;       with one console message. The request path checks the name with
;       rexMatchp; the timer (retry-list sweep) uses string functions only.
;     Measured headless on 17.4 (2026-09-19): after a runtime error unwinds
;     out of load(), deleteFile on that file fails with "permission denied"
;     until gc(); with the error caught inside the request (the client's v2
;     wrapper) load returns t and the delete succeeds. renameFile raises
;     "permission denied" on a file held open, raises "file exists" when the
;     target exists, and returns nil when the source is missing. Every file
;     written through outfile ends its lines with CR LF, so clients must
;     normalise line ends before parsing resp.txt, resp.done or poller.state.
;
; 2026-08-19  Arm the poller at load time, opted in per machine by a marker
;     [*] The marker is not redundant. A copy of this file may be placed
;       on many machines, and ccbridge runs any SKILL file placed in req.il.
;       Arming unconditionally would open a code execution channel on
;       machines whose users never asked for one. Opt in by creating an
;       empty file named enable in ccBridgeDir; machines without the marker
;       behave exactly as before.
;     [*] A req.il present at load time is stale by definition (nobody can
;       send a request to a process that does not exist yet), so it is
;       discarded before arming. v1: if it could not be discarded, do not arm,
;       because arming would run that request at startup, which is exactly
;       what must not happen. (v2 keeps "never run it" and arms anyway; see
;       2026-09-19.)
;     Verified: restarts on 2026-08-19 and 2026-08-20 both armed
;     automatically, and the second discarded the req.il stuck the day before.
;
; 2026-08-19  Both deleteFile calls wrapped in errset; stop polling when the
;             delete fails
;     [*] errset alone would be worse than before: a req.il that was not
;       deleted would be picked up by the next poll and run again, forever.
;       So a failed delete called ccBridgeUnwatch() and printed what to do.
;       (v2 replaces the mechanism, not the invariant; see 2026-09-19.)
;     The unguarded deleteFile did fail in practice (the writer still held
;     the handle). The error escaped prog, left
;     ccBridgeBusy stuck at t and wrote no response, although the request
;     had already run. On
;     2026-08-19 the new path fired for real and behaved as designed:
;     response sent, busy cleared, polling stopped.
;
; Note: if you keep more than one copy of this file, keep them identical.
; -----------------------------------------------------------------------------
;=============================================================================

/* The IO directory: <USERPROFILE>/.ccbridge/<COMPUTERNAME>. USERPROFILE must be a folder on a drive: letter, colon, slash of either kind, and a name. A bare drive root is refused, because a folder made there inherits write access for other accounts. Inputs: none. Returns: path string, or nil when either variable is unusable */
defun( ccBridgeDefaultDir ()
    prog( (ccb2_home ccb2_host ccb2_i)
        ccb2_home = getShellEnvVar("USERPROFILE")
        ccb2_host = getShellEnvVar("COMPUTERNAME")
        unless( and( stringp(ccb2_home) stringp(ccb2_host)) return(nil))
        unless( and( greaterp(strlen(ccb2_home) 2) greaterp(strlen(ccb2_host) 0)) return(nil))
        unless( index("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz" substring(ccb2_home 1 1)) return(nil))
        unless( equal(substring(ccb2_home 2 1) ":") return(nil))
        unless( member(substring(ccb2_home 3 1) '("/" "\\")) return(nil))
        ccb2_i = 4
        while( member(substring(ccb2_home ccb2_i 1) '("/" "\\")) ccb2_i = plus(ccb2_i 1))
        when( greaterp(ccb2_i strlen(ccb2_home)) return(nil))
        return(strcat(ccb2_home "/.ccbridge/" ccb2_host))
    )
)

ccBridgeDir = ccBridgeDefaultDir()
ccBridgeVersion = "2"

; Everything below survives a reload of this file (see the change log).
unless( boundp('ccBridgeBusy) ccBridgeBusy = nil)
unless( boundp('ccBridgeBusyTicks) ccBridgeBusyTicks = 0)
unless( boundp('ccBridgeBusySince) ccBridgeBusySince = 0)
unless( boundp('ccBridgeTimerId) ccBridgeTimerId = nil)
unless( boundp('ccBridgeGraves) ccBridgeGraves = nil)
unless( boundp('ccBridgeSeq) ccBridgeSeq = "0")
unless( boundp('ccBridgeRaw) ccBridgeRaw = nil)
unless( boundp('ccBridgeSavePort) ccBridgeSavePort = nil)
unless( boundp('ccBridgeSaveErr) ccBridgeSaveErr = nil)
unless( boundp('ccBridgeOutPort) ccBridgeOutPort = nil)
unless( boundp('ccBridgeCount) ccBridgeCount = 0)
unless( boundp('ccBridgeTick) ccBridgeTick = 0)
unless( boundp('ccBridgePosted) ccBridgePosted = nil)
unless( boundp('ccBridgePostedTicks) ccBridgePostedTicks = 0)
unless( boundp('ccBridgeClaimFails) ccBridgeClaimFails = 0)
unless( boundp('ccBridgeStaleTime) ccBridgeStaleTime = nil)
unless( boundp('ccBridgeCurRun) ccBridgeCurRun = nil)
unless( boundp('ccBridgeCurOut) ccBridgeCurOut = nil)
unless( boundp('ccBridgeCurSeq) ccBridgeCurSeq = "unknown")
unless( boundp('ccBridgeCapture) ccBridgeCapture = "yes")
unless( boundp('ccBridgeLastClaim) ccBridgeLastClaim = "")
unless( boundp('ccBridgeLastSeq) ccBridgeLastSeq = "")
unless( boundp('ccBridgeLastErr) ccBridgeLastErr = "")
unless( boundp('ccBridgeOwnPort) ccBridgeOwnPort = nil)
unless( boundp('ccBridgeOwnToken) ccBridgeOwnToken = "")
unless( boundp('ccBridgeMayAcquire) ccBridgeMayAcquire = t)
unless( boundp('ccBridgeReleasePending) ccBridgeReleasePending = nil)
unless( boundp('ccBridgeRetryId) ccBridgeRetryId = nil)
unless( boundp('ccBridgeRetryCount) ccBridgeRetryCount = 0)
unless( boundp('ccBridgeRetryBase) ccBridgeRetryBase = nil)

; Session id: seconds since the epoch at first load, digits only. It names the
; claimed files and lets a client tell this session's poller.state from an
; older one.
unless( boundp('ccBridgeSession)
    ccBridgeSession = "0"
    let( (ccb2_t)
        ccb2_t = errset(stringToTime(getCurrentTime()))
        when( and( ccb2_t car(ccb2_t))
            ccBridgeSession = sprintf(nil "%d" car(ccb2_t)))
    )
)

; Every local and parameter below starts with ccb2_: SKILL binds them
; dynamically, and request code runs inside ccBridgeRun (see the change log).

/* Builds an absolute path inside the bridge IO directory. Without a directory the name starts with characters Windows does not allow in a file name, so it matches no file and none can be created. Inputs: name (string). Returns: path string */
defun( ccBridgePath (ccb2_name)
    strcat(if( ccBridgeDir ccBridgeDir "<no-io-dir>") "/" ccb2_name)
)

/* Ensures the bridge IO directory exists. Inputs: none. Returns: t if usable, nil otherwise */
defun( ccBridgeEnsureDir ()
    prog( ()
        unless( ccBridgeDir return(nil))
        when( isDir(ccBridgeDir) return(t))
        ; createDir makes one level only (measured on 17.4), so the parent of
        ; the default directory comes first. The profile is never created.
        when( equal(ccBridgeDir ccBridgeDefaultDir())
            errset(createDir(strcat(getShellEnvVar("USERPROFILE") "/.ccbridge")))
        )
        errset(createDir(ccBridgeDir))
        return(isDir(ccBridgeDir))
    )
)

/* Says on the console why there is no usable IO directory. Inputs: none. Returns: nil */
defun( ccBridgeNoDir ()
    prog( ()
        if( ccBridgeDir then
            axlMsgPut("ccbridge: the IO directory %s does not exist and could not be created; the bridge stays off" ccBridgeDir)
        else
            axlMsgPut("ccbridge: no IO directory: USERPROFILE must be a folder on a drive and COMPUTERNAME must not be empty; the bridge stays off")
        )
        return(nil)
    )
)

/* True while this session holds owner.lock open. Timer-safe. Inputs: none. Returns: t or nil */
defun( ccBridgeOwns ()
    prog( ()
        unless( ccBridgeOwnPort return(nil))
        return(if( car(errset(openportp(ccBridgeOwnPort))) t nil))
    )
)

/* Reserves a token <session>-<n> no other process can get: createDir returns t for one caller only. Inputs: none. Returns: token string, or nil */
defun( ccBridgeReserve ()
    prog( (ccb2_tok ccb2_i)
        ccb2_i = 1
        while( lessp(ccb2_i 1000)
            ccb2_tok = sprintf(nil "%s-%d" ccBridgeSession ccb2_i)
            when( car(errset(createDir(ccBridgePath(strcat("own-" ccb2_tok))))) return(ccb2_tok))
            ccb2_i = plus(ccb2_i 1)
        )
        return(nil)
    )
)

/* True if line is tok and nothing but a line end follows. Inputs: line, tok (strings). Returns: t or nil */
defun( ccBridgeTokenLine (ccb2_line ccb2_tok)
    prog( (ccb2_n)
        unless( stringp(ccb2_line) return(nil))
        ccb2_n = strlen(ccb2_tok)
        unless( greaterp(strlen(ccb2_line) ccb2_n) return(nil))
        unless( equal(substring(ccb2_line 1 ccb2_n) ccb2_tok) return(nil))
        return(not( index("0123456789" substring(ccb2_line plus(ccb2_n 1) 1))))
    )
)

/* The steps of ccBridgeOwn that need the reserved token. Inputs: tok. Returns: t if owner.lock is ours and held open, nil otherwise */
defun( ccBridgeOwnAs (ccb2_tok)
    prog( (ccb2_lock ccb2_tmp ccb2_o ccb2_p ccb2_r ccb2_line)
        ccb2_lock = ccBridgePath("owner.lock")
        ccb2_tmp = ccBridgePath(strcat("owner-" ccb2_tok ".tmp"))
        ; The file outlives its owner, but cannot be deleted while one lives.
        when( isFile(ccb2_lock) errset(deleteFile(ccb2_lock)))
        when( isFile(ccb2_lock) return(nil))
        ccb2_o = errset(outfile(ccb2_tmp "w"))
        unless( ccb2_o return(nil))
        ccb2_p = car(ccb2_o)
        unless( ccb2_p return(nil))
        ccb2_r = errset(fprintf(ccb2_p "%s\n" ccb2_tok))
        errset(close(ccb2_p))
        unless( ccb2_r return(nil))
        ; Fails when somebody else put owner.lock there first.
        ccb2_r = errset(renameFile(ccb2_tmp ccb2_lock))
        unless( and( ccb2_r car(ccb2_r)) return(nil))
        ccb2_o = errset(infile(ccb2_lock))
        unless( ccb2_o return(nil))
        ccb2_p = car(ccb2_o)
        unless( ccb2_p return(nil))
        ; Another session may have replaced the file before it was open here.
        errset(gets(ccb2_line ccb2_p))
        unless( ccBridgeTokenLine(ccb2_line ccb2_tok)
            errset(close(ccb2_p))
            return(nil)
        )
        ccBridgeOwnPort = ccb2_p
        ccBridgeOwnToken = ccb2_tok
        return(t)
    )
)

/* Makes this session the owner of the IO directory, unless another living one is. Any error counts as not owned. Inputs: none. Returns: t if this session owns it, nil otherwise */
defun( ccBridgeOwn ()
    prog( (ccb2_tok ccb2_ok)
        when( ccBridgeOwns() return(t))
        ccBridgeOwnPort = nil
        ccb2_tok = ccBridgeReserve()
        unless( ccb2_tok return(nil))
        ccb2_ok = car(errset(ccBridgeOwnAs(ccb2_tok)))
        errset(deleteFile(ccBridgePath(strcat("owner-" ccb2_tok ".tmp"))))
        errset(deleteDir(ccBridgePath(strcat("own-" ccb2_tok))))
        return(ccb2_ok)
    )
)

/* Gives the ownership up. Inputs: none. Returns: t, or nil when there was none */
defun( ccBridgeRelease ()
    prog( ()
        unless( ccBridgeOwns() return(nil))
        errset(close(ccBridgeOwnPort))
        ccBridgeOwnPort = nil
        ccBridgeOwnToken = ""
        errset(deleteFile(ccBridgePath("owner.lock")))
        return(t)
    )
)

/* Printable form of any value for a console message, capped at 200 characters. Inputs: x. Returns: string */
defun( ccBridgeShow (ccb2_x)
    prog( (ccb2_s)
        ccb2_s = if( stringp(ccb2_x) ccb2_x sprintf(nil "%L" ccb2_x))
        when( greaterp(strlen(ccb2_s) 200) ccb2_s = substring(ccb2_s 1 200))
        return(ccb2_s)
    )
)

/* Basename of path when its directory is exactly ccBridgeDir, else nil. String functions only, so the timer may call it. Inputs: path. Returns: basename string or nil */
defun( ccBridgeBaseInDir (ccb2_path)
    prog( (ccb2_tail ccb2_n ccb2_dirLen)
        unless( stringp(ccb2_path) return(nil))
        ccb2_tail = rindex(ccb2_path "/")
        unless( stringp(ccb2_tail) return(nil))
        ccb2_n = strlen(ccb2_tail)
        unless( greaterp(ccb2_n 1) return(nil))
        ccb2_dirLen = difference(strlen(ccb2_path) ccb2_n)
        unless( greaterp(ccb2_dirLen 0) return(nil))
        unless( equal(substring(ccb2_path 1 ccb2_dirLen) ccBridgeDir) return(nil))
        return(substring(ccb2_tail 2 sub1(ccb2_n)))
    )
)

/* True for a file ccBridgeRun may delete, or read when outOnly: run-<digits>-<digits>.out (outOnly), also .il and exactly ccBridgePath("out.tmp") (not outOnly), directly in ccBridgeDir. Uses rexMatchp: request path and load time only, never the timer. Inputs: path, outOnly. Returns: t or nil */
defun( ccBridgeClaimedPath (ccb2_path ccb2_outOnly)
    prog( (ccb2_base)
        ccb2_base = ccBridgeBaseInDir(ccb2_path)
        unless( ccb2_base return(nil))
        when( car(errset(rexMatchp("^run-[0-9][0-9]*-[0-9][0-9]*[.]out$" ccb2_base))) return(t))
        when( ccb2_outOnly return(nil))
        when( car(errset(rexMatchp("^run-[0-9][0-9]*-[0-9][0-9]*[.]il$" ccb2_base))) return(t))
        return(equal(ccb2_path ccBridgePath("out.tmp")))
    )
)

/* True if s is <digits>-<digits>. String functions only. Inputs: s. Returns: t or nil */
defun( ccBridgeTokenp (ccb2_s)
    prog( (ccb2_i ccb2_n ccb2_c ccb2_dash)
        unless( stringp(ccb2_s) return(nil))
        ccb2_n = strlen(ccb2_s)
        ccb2_dash = 0
        ccb2_i = 1
        while( lessp(ccb2_i plus(ccb2_n 1))
            ccb2_c = substring(ccb2_s ccb2_i 1)
            if( equal(ccb2_c "-") then
                unless( and( zerop(ccb2_dash) greaterp(ccb2_i 1) lessp(ccb2_i ccb2_n)) return(nil))
                ccb2_dash = ccb2_i
            else
                unless( index("0123456789" ccb2_c) return(nil))
            )
            ccb2_i = plus(ccb2_i 1)
        )
        return(greaterp(ccb2_dash 0))
    )
)

/* Timer-safe twin of ccBridgeClaimedPath(path nil) for the retry list: the same rule, string functions only. Inputs: path. Returns: t or nil */
defun( ccBridgeGravePath (ccb2_path)
    prog( (ccb2_base ccb2_n ccb2_mid)
        when( equal(ccb2_path ccBridgePath("out.tmp")) return(t))
        ccb2_base = ccBridgeBaseInDir(ccb2_path)
        unless( ccb2_base return(nil))
        ccb2_n = strlen(ccb2_base)
        unless( greaterp(ccb2_n 9) return(nil))
        unless( equal(substring(ccb2_base 1 4) "run-") return(nil))
        ccb2_mid = nil
        when( equal(substring(ccb2_base difference(ccb2_n 2) 3) ".il")
            ccb2_mid = substring(ccb2_base 5 difference(ccb2_n 7))
        )
        when( equal(substring(ccb2_base difference(ccb2_n 3) 4) ".out")
            ccb2_mid = substring(ccb2_base 5 difference(ccb2_n 8))
        )
        return(ccBridgeTokenp(ccb2_mid))
    )
)

/* Streams a claimed .out file into an already open output port; any other path is refused. Inputs: port, path (string). Returns: t */
defun( ccBridgeCopyInto (ccb2_port ccb2_path)
    prog( (ccb2_p ccb2_line)
        unless( and( stringp(ccb2_path) greaterp(strlen(ccb2_path) 0)) return(t))
        unless( ccBridgeClaimedPath(ccb2_path t)
            axlMsgPut("ccbridge: refused to copy %s into the response: not a claimed .out file in the bridge directory" ccBridgeShow(ccb2_path))
            return(t)
        )
        unless( isFile(ccb2_path) return(t))
        ccb2_p = infile(ccb2_path)
        unless( ccb2_p return(t))
        while( gets(ccb2_line ccb2_p)
            fprintf(ccb2_port "%s" ccb2_line)
        )
        close(ccb2_p)
        return(t)
    )
)

/* Renders the last caught error, capped at 300 characters. Inputs: none. Returns: string */
defun( ccBridgeErrText ()
    prog( (ccb2_s)
        ccb2_s = sprintf(nil "%L" errset.errset)
        when( greaterp(strlen(ccb2_s) 300) ccb2_s = substring(ccb2_s 1 300))
        return(ccb2_s)
    )
)

/* Returns seq if it is 1 to 40 characters of [-0-9A-Za-z], else "invalid". Request path only, never the timer. Inputs: seq. Returns: string */
defun( ccBridgeSafeSeq (ccb2_seq)
    prog( ()
        unless( stringp(ccb2_seq) return("invalid"))
        unless( and( greaterp(strlen(ccb2_seq) 0) lessp(strlen(ccb2_seq) 41)) return("invalid"))
        unless( car(errset(rexMatchp("^[-0-9A-Za-z]*$" ccb2_seq))) return("invalid"))
        return(ccb2_seq)
    )
)

/* Restores ports saved by an interrupted request and closes its capture port. Inputs: none. Returns: t */
defun( ccBridgeRestorePorts ()
    prog( ()
        when( ccBridgeSaveErr
            errport = ccBridgeSaveErr
            ccBridgeSaveErr = nil
        )
        when( ccBridgeSavePort
            poport = ccBridgeSavePort
            ccBridgeSavePort = nil
        )
        when( ccBridgeOutPort
            errset(close(ccBridgeOutPort))
            ccBridgeOutPort = nil
        )
        return(t)
    )
)

/* Restores the default SKILL output port and clears the busy flag. Inputs: none. Returns: t */
defun( ccBridgeReset ()
    prog( ()
        ccBridgeRestorePorts()
        ccBridgeBusy = nil
        ccBridgeBusyTicks = 0
        ccBridgePosted = nil
        ccBridgePostedTicks = 0
        axlMsgPut("ccbridge: output port restored")
        return(t)
    )
)

/* Writes the response file and its completion marker. Inputs: seq, status, outPath, result, claim, capture (strings). Returns: t, or nil if either file could not be written */
defun( ccBridgeRespond2 (ccb2_seq ccb2_status ccb2_outPath ccb2_result ccb2_claim ccb2_capture)
    prog( (ccb2_safe ccb2_o ccb2_p ccb2_w ccb2_d ccb2_done)
        ccb2_safe = ccBridgeSafeSeq(ccb2_seq)
        ccb2_o = errset(outfile(ccBridgePath("resp.txt") "w"))
        unless( ccb2_o return(nil))
        ccb2_p = car(ccb2_o)
        unless( ccb2_p return(nil))
        ccb2_w = errset(
            progn(
                fprintf(ccb2_p "CCBRIDGE/1\n")
                fprintf(ccb2_p "seq: %s\n" ccb2_safe)
                fprintf(ccb2_p "status: %s\n" ccb2_status)
                fprintf(ccb2_p "bridge: %s\n" ccBridgeVersion)
                fprintf(ccb2_p "claim: %s\n" ccb2_claim)
                fprintf(ccb2_p "capture: %s\n" ccb2_capture)
                fprintf(ccb2_p "---OUTPUT---\n")
                ccBridgeCopyInto(ccb2_p ccb2_outPath)
                fprintf(ccb2_p "\n---RESULT---\n")
                fprintf(ccb2_p "%s\n" ccb2_result)
                fprintf(ccb2_p "---END---\n")
                t
            )
        )
        errset(close(ccb2_p))
        unless( ccb2_w return(nil))
        ccb2_d = errset(outfile(ccBridgePath("resp.done") "w"))
        unless( ccb2_d return(nil))
        ccb2_done = car(ccb2_d)
        unless( ccb2_done return(nil))
        errset(fprintf(ccb2_done "%s\n" ccb2_safe))
        errset(close(ccb2_done))
        return(t)
    )
)

/* v1 signature, kept because a v1 ccBridgeExec still running during an in-session upgrade calls it by name. Inputs: seq, status, outPath, result (strings). Returns: t or nil */
defun( ccBridgeRespond (seq status outPath result)
    ccBridgeRespond2(seq status outPath result ccBridgeLastClaim ccBridgeCapture)
)

/* Writes the poller.state lines to an open port. done, claim-failed and internal-error always say busy: no, because each ends a request. Inputs: p (port), reason (string). Returns: t */
defun( ccBridgeStateLines (ccb2_p ccb2_reason)
    prog( (ccb2_busy)
        ccb2_busy = and( ccBridgeBusy not( member(ccb2_reason '("done" "claim-failed" "internal-error"))))
        fprintf(ccb2_p "CCBRIDGE-STATE/1\n")
        fprintf(ccb2_p "bridge: %s\n" ccBridgeVersion)
        fprintf(ccb2_p "session: %s\n" ccBridgeSession)
        fprintf(ccb2_p "reason: %s\n" ccb2_reason)
        fprintf(ccb2_p "time: %s\n" getCurrentTime())
        fprintf(ccb2_p "armed: %s\n" if( ccBridgeTimerId "yes" "no"))
        fprintf(ccb2_p "tick: %d\n" ccBridgeTick)
        fprintf(ccb2_p "busy: %s\n" if( ccb2_busy "yes" "no"))
        fprintf(ccb2_p "busy_ticks: %d\n" ccBridgeBusyTicks)
        fprintf(ccb2_p "busy_since: %d\n" ccBridgeBusySince)
        fprintf(ccb2_p "posted_ticks: %d\n" ccBridgePostedTicks)
        fprintf(ccb2_p "claim_fails: %d\n" ccBridgeClaimFails)
        fprintf(ccb2_p "graves: %d\n" length(ccBridgeGraves))
        fprintf(ccb2_p "stale_pending: %s\n" if( ccBridgeStaleTime "yes" "no"))
        fprintf(ccb2_p "last_claim: %s\n" ccBridgeLastClaim)
        fprintf(ccb2_p "last_seq: %s\n" ccBridgeLastSeq)
        fprintf(ccb2_p "last_error: %s\n" ccBridgeLastErr)
        fprintf(ccb2_p "end: ok\n")
        return(t)
    )
)

/* Rewrites poller.state; the file mtime is the heartbeat. Only the owner writes it. Inputs: reason (string). Returns: t, or nil if it could not be written */
defun( ccBridgeWriteState (ccb2_reason)
    prog( (ccb2_o ccb2_p)
        unless( ccBridgeDir return(nil))
        unless( ccBridgeOwns() return(nil))
        ccb2_o = errset(outfile(ccBridgePath("poller.state") "w"))
        unless( ccb2_o return(nil))
        ccb2_p = car(ccb2_o)
        unless( ccb2_p return(nil))
        errset(ccBridgeStateLines(ccb2_p ccb2_reason))
        errset(close(ccb2_p))
        return(t)
    )
)

/* Picks the next free claim token <session>-<n>. Inputs: none. Returns: token string, or nil */
defun( ccBridgeNextToken ()
    prog( (ccb2_tok ccb2_i)
        ccb2_i = 0
        while( lessp(ccb2_i 1000)
            ccBridgeCount = plus(ccBridgeCount 1)
            ccb2_tok = sprintf(nil "%s-%d" ccBridgeSession ccBridgeCount)
            unless( or( isFile(ccBridgePath(strcat("run-" ccb2_tok ".il")))
                        isFile(ccBridgePath(strcat("run-" ccb2_tok ".out"))))
                return(ccb2_tok)
            )
            ccb2_i = plus(ccb2_i 1)
        )
        return(nil)
    )
)

/* Claims req.il by renaming it to run. Inputs: req, run (paths). Returns: t if this call now owns the request, nil otherwise (nothing ran) */
defun( ccBridgeClaim (ccb2_req ccb2_run)
    prog( (ccb2_mt ccb2_len ccb2_r)
        when( isFile(ccb2_run)
            ccBridgeLastErr = "claim target already exists"
            return(nil)
        )
        ccb2_mt = car(errset(fileTimeModified(ccb2_req)))
        ccb2_len = car(errset(fileLength(ccb2_req)))
        ; A raised error means the file is held open (measured: "permission
        ; denied"). A nil value means req.il vanished. Either way nothing runs.
        ccb2_r = errset(renameFile(ccb2_req ccb2_run))
        unless( ccb2_r
            ccBridgeLastErr = ccBridgeErrText()
            return(nil)
        )
        unless( car(ccb2_r)
            ccBridgeLastErr = "req.il vanished before it could be claimed"
            return(nil)
        )
        unless( isFile(ccb2_run)
            ccBridgeLastErr = "renameFile returned t but the claimed file is missing"
            return(nil)
        )
        ; Exclusivity guard: had renameFile copied instead of moving, the same
        ; req.il would still be there. Fail safe: drop the copy, run nothing.
        when( isFile(ccb2_req)
            when( and( equal(car(errset(fileTimeModified(ccb2_req))) ccb2_mt)
                       equal(car(errset(fileLength(ccb2_req))) ccb2_len))
                ccBridgeLastErr = "renameFile left req.il in place; claim not exclusive"
                errset(deleteFile(ccb2_run))
                return(nil)
            )
        )
        return(t)
    )
)

/* Counts a failed claim and reports the 1st and every 100th. Inputs: none. Returns: t */
defun( ccBridgeClaimFailed ()
    prog( ()
        ccBridgeClaimFails = plus(ccBridgeClaimFails 1)
        when( or( equal(ccBridgeClaimFails 1) zerop(mod(ccBridgeClaimFails 100)))
            axlMsgPut("ccbridge: req.il could not be claimed (attempt %d); it did not run and will be retried: %s" ccBridgeClaimFails ccBridgeLastErr)
            errset(ccBridgeWriteState("claim-failed"))
        )
        return(t)
    )
)

/* Deletes a claimed file, or puts it on the retry list. Any path that is not a claimed file in ccBridgeDir is refused. Inputs: path. Returns: t if gone, nil if refused or kept for retry */
defun( ccBridgeBury (ccb2_path)
    prog( ()
        unless( ccBridgeClaimedPath(ccb2_path nil)
            ccBridgeLastErr = "refused to delete a path that is not a claimed file in the bridge directory"
            axlMsgPut("ccbridge: refused to delete %s: not a claimed file in the bridge directory" ccBridgeShow(ccb2_path))
            return(nil)
        )
        unless( isFile(ccb2_path) return(t))
        unless( errset(deleteFile(ccb2_path)) ccBridgeLastErr = ccBridgeErrText())
        unless( isFile(ccb2_path) return(t))
        ; A port leaked by an aborted load() is closed only by garbage
        ; collection (measured on 17.4), so collect once and retry.
        errset(gc())
        errset(deleteFile(ccb2_path))
        unless( isFile(ccb2_path) return(t))
        unless( member(ccb2_path ccBridgeGraves)
            when( lessp(length(ccBridgeGraves) 200)
                ccBridgeGraves = cons(ccb2_path ccBridgeGraves)
                axlMsgPut("ccbridge: could not delete %s; will retry, polling continues" ccb2_path)
                when( equal(length(ccBridgeGraves) 100)
                    axlMsgPut("ccbridge: 100 files could not be deleted; restart Allegro when convenient")
                )
                errset(ccBridgeWriteState("cleanup-pending"))
            )
        )
        return(nil)
    )
)

/* Retries every file on the retry list; drops, with a message, anything that is not a claimed file. Timer-safe: file I/O and string functions only. Inputs: none. Returns: t */
defun( ccBridgeSweepGraves ()
    prog( (ccb2_keep)
        ccb2_keep = nil
        foreach( ccb2_g ccBridgeGraves
            if( ccBridgeGravePath(ccb2_g) then
                errset(deleteFile(ccb2_g))
                when( isFile(ccb2_g) ccb2_keep = cons(ccb2_g ccb2_keep))
            else
                axlMsgPut("ccbridge: refused to delete %s: not a claimed file in the bridge directory" ccBridgeShow(ccb2_g))
            )
        )
        ccBridgeGraves = ccb2_keep
        return(t)
    )
)

/* True while the quarantined pre-session req.il is still there; deletes it when it can. Inputs: none. Returns: t if req.il is the stale file */
defun( ccBridgeIsStale ()
    prog( (ccb2_req ccb2_mt)
        unless( ccBridgeStaleTime return(nil))
        ccb2_req = ccBridgePath("req.il")
        unless( isFile(ccb2_req)
            ccBridgeStaleTime = nil
            return(nil)
        )
        ; ccBridgeStaleAny: the mtime was unreadable at load, so every req.il
        ; counts as stale until one delete succeeds.
        unless( eq(ccBridgeStaleTime 'ccBridgeStaleAny)
            ccb2_mt = car(errset(fileTimeModified(ccb2_req)))
            unless( equal(ccb2_mt ccBridgeStaleTime)
                ccBridgeStaleTime = nil
                return(nil)
            )
        )
        errset(deleteFile(ccb2_req))
        when( isFile(ccb2_req) return(t))
        ccBridgeStaleTime = nil
        axlMsgPut("ccbridge: stale req.il from a previous session discarded")
        errset(ccBridgeWriteState("stale-discarded"))
        return(t)
    )
)

/* Load-time sweep of claimed files and v1's out.tmp left by an earlier session; ccBridgeBury refuses anything else. Inputs: none. Returns: t, or nil if the directory could not be listed */
defun( ccBridgeStartupSweep ()
    prog( (ccb2_r)
        ccb2_r = errset(getDirFiles(ccBridgeDir))
        unless( ccb2_r return(nil))
        foreach( ccb2_f car(ccb2_r)
            when( and( stringp(ccb2_f) greaterp(strlen(ccb2_f) 4))
                when( equal(substring(ccb2_f 1 4) "run-") ccBridgeBury(ccBridgePath(ccb2_f)))
            )
            when( equal(ccb2_f "out.tmp") ccBridgeBury(ccBridgePath(ccb2_f)))
        )
        return(t)
    )
)

/* What a new owner does first: sweeps claimed files, and discards the req.il that is already there. It was not sent to this session and is never run; when it cannot be deleted it is quarantined by its mtime (or, when even that is unreadable, until a delete succeeds). Inputs: none. Returns: t, or nil when this session is not the owner */
defun( ccBridgeTakeover ()
    prog( (ccb2_req)
        unless( ccBridgeOwns() return(nil))
        ccBridgeStaleTime = nil
        ccBridgeStartupSweep()
        ccb2_req = ccBridgePath("req.il")
        when( isFile(ccb2_req)
            axlMsgPut("ccbridge: discarding a req.il that was not sent to this session")
            errset(deleteFile(ccb2_req))
            when( isFile(ccb2_req)
                ccBridgeStaleTime = car(errset(fileTimeModified(ccb2_req)))
                unless( ccBridgeStaleTime ccBridgeStaleTime = 'ccBridgeStaleAny)
                axlMsgPut("ccbridge: that req.il is locked; it will be discarded, never run, once it can be deleted")
                errset(ccBridgeWriteState("stale-pending"))
            )
        )
        return(t)
    )
)

/* Reads the seq from line 1 of a claimed request, textually. Inputs: run (path). Returns: seq, "invalid", or nil when line 1 is not a seq line */
defun( ccBridgeReadSeq (ccb2_file)
    prog( (ccb2_o ccb2_p ccb2_r ccb2_line ccb2_parts)
        ccb2_o = errset(infile(ccb2_file))
        unless( ccb2_o return(nil))
        ccb2_p = car(ccb2_o)
        unless( ccb2_p return(nil))
        ccb2_r = errset(gets(ccb2_line ccb2_p))
        errset(close(ccb2_p))
        unless( ccb2_r return(nil))
        ccb2_line = car(ccb2_r)
        unless( stringp(ccb2_line) return(nil))
        unless( greaterp(strlen(ccb2_line) 15) return(nil))
        unless( equal(substring(ccb2_line 1 15) "ccBridgeSeq = \"") return(nil))
        ccb2_parts = parseString(ccb2_line "\"")
        unless( greaterp(length(ccb2_parts) 1) return("invalid"))
        return(ccBridgeSafeSeq(cadr(ccb2_parts)))
    )
)

/* Claims, runs and answers one request. Seq, claim token and capture port stay in ccb2_ locals, so a nested request cannot change this frame's answer. Inputs: none. Returns: t if a request was handled, nil if none was claimed */
defun( ccBridgeRun ()
    prog( (ccb2_req ccb2_tok ccb2_run ccb2_out ccb2_seq ccb2_o ccb2_p ccb2_savePo ccb2_saveErr ccb2_ok ccb2_cap ccb2_status ccb2_result)
        ccb2_req = ccBridgePath("req.il")
        ccb2_tok = ccBridgeNextToken()
        unless( ccb2_tok
            ccBridgeLastErr = "no free run-* name"
            ccBridgeClaimFailed()
            return(nil)
        )
        ccb2_run = ccBridgePath(strcat("run-" ccb2_tok ".il"))
        ccb2_out = ccBridgePath(strcat("run-" ccb2_tok ".out"))
        unless( ccBridgeClaim(ccb2_req ccb2_run)
            ccBridgeClaimFailed()
            return(nil)
        )
        ccBridgeClaimFails = 0
        ccBridgeLastErr = ""
        ccBridgeCurRun = ccb2_run
        ccBridgeCurOut = ccb2_out
        ccBridgeLastClaim = ccb2_tok
        ccb2_seq = ccBridgeReadSeq(ccb2_run)
        ccBridgeCurSeq = if( ccb2_seq ccb2_seq "unknown")
        ccBridgeLastSeq = ccBridgeCurSeq
        errset(ccBridgeWriteState("claimed"))
        ccBridgeSeq = "unknown"
        ccBridgeRaw = 'ccBridgeNoResult
        ccb2_savePo = poport
        ccb2_saveErr = errport
        ccBridgeSavePort = ccb2_savePo
        ccBridgeSaveErr = ccb2_saveErr
        ccb2_o = errset(outfile(ccb2_out "w"))
        ccb2_p = if( ccb2_o car(ccb2_o) nil)
        ccBridgeOutPort = ccb2_p
        ccb2_cap = if( ccb2_p "yes" "no")
        ccBridgeCapture = ccb2_cap
        when( ccb2_p poport = ccb2_p)
        ccb2_ok = errset( progn( errport = poport load(ccb2_run)) t)
        errport = ccb2_saveErr
        poport = ccb2_savePo
        ccBridgeSavePort = nil
        ccBridgeSaveErr = nil
        when( ccb2_p errset(close(ccb2_p)))
        ccBridgeOutPort = nil
        ; No seq line in the file (an old client): fall back to the global.
        unless( ccb2_seq ccb2_seq = ccBridgeSafeSeq(ccBridgeSeq))
        ccBridgeCurSeq = ccb2_seq
        ccBridgeLastSeq = ccb2_seq
        ccb2_status = if( ccb2_ok "ok" "error")
        ccb2_result = if( ccb2_ok sprintf(nil "%L" ccBridgeRaw) "see OUTPUT section")
        unless( ccBridgeRespond2(ccb2_seq ccb2_status ccb2_out ccb2_result ccb2_tok ccb2_cap)
            axlMsgPut("ccbridge: could not write resp.txt -- check that %s is writable" ccBridgeDir)
        )
        ccBridgeBury(ccb2_run)
        ccBridgeBury(ccb2_out)
        ccBridgeCurRun = nil
        ccBridgeCurOut = nil
        return(t)
    )
)

/* Executes one pending bridge request if present and if this session owns the IO directory. A session without the enable marker may become the owner here (see the change log). The done and internal-error states are written after busy is cleared. Inputs: none. Returns: t if attempted, nil otherwise */
defun( ccBridgeExec ()
    prog( (ccb2_r ccb2_reason)
        unless( ccBridgeEnsureDir() return(nil))
        ccBridgePosted = nil
        ccBridgePostedTicks = 0
        when( ccBridgeBusy return(nil))
        unless( ccBridgeOwns()
            unless( ccBridgeMayAcquire return(nil))
            unless( isFile(ccBridgePath("req.il")) return(nil))
            unless( ccBridgeOwn()
                ccBridgeRefused()
                return(nil)
            )
        )
        unless( isFile(ccBridgePath("req.il")) return(nil))
        when( ccBridgeIsStale() return(nil))
        ccBridgeBusy = t
        ccBridgeBusyTicks = 0
        ccBridgeBusySince = ccBridgeTick
        ccBridgeCurRun = nil
        ccBridgeCurOut = nil
        ccBridgeCurSeq = "unknown"
        ccb2_reason = nil
        ccb2_r = errset(ccBridgeRun())
        if( ccb2_r then
            when( car(ccb2_r) ccb2_reason = "done")
        else
            ccBridgeLastErr = ccBridgeErrText()
            ccBridgeRestorePorts()
            ; Answer only a request this session actually claimed; it may have run.
            when( ccBridgeCurRun
                errset(ccBridgeRespond2(ccBridgeCurSeq "error" if( ccBridgeCurOut ccBridgeCurOut "") "\"internal error in ccbridge; the request may have run\"" ccBridgeLastClaim "no"))
                ccBridgeBury(ccBridgeCurRun)
                when( ccBridgeCurOut ccBridgeBury(ccBridgeCurOut))
                ccBridgeCurRun = nil
                ccBridgeCurOut = nil
            )
            axlMsgPut("ccbridge: internal error while handling a request: %s" ccBridgeLastErr)
            ccb2_reason = "internal-error"
        )
        ccBridgeBusy = nil
        when( ccb2_reason errset(ccBridgeWriteState(ccb2_reason)))
        when( ccBridgeReleasePending ccBridgeFinishRelease())
        return(t)
    )
)

/* One poller tick: heartbeat, retry list, and a post when a request waits. File I/O and axlShellPost only. Inputs: none. Returns: t */
defun( ccBridgePollBody ()
    prog( ()
        unless( ccBridgeDir return(t))
        ; Only request code that closed the port gets here.
        unless( ccBridgeOwns()
            ccBridgeStopTimer()
            axlMsgPut("ccbridge: this Allegro no longer owns the IO directory; polling stopped, type ccbridgewatch to start it again")
            return(t)
        )
        ccBridgeTick = plus(ccBridgeTick 1)
        when( zerop(mod(ccBridgeTick 15))
            ccBridgeSweepGraves()
            ccBridgeWriteState("tick")
        )
        ; Busy: count only. Clearing it here would start a nested request.
        when( ccBridgeBusy
            ccBridgeBusyTicks = plus(ccBridgeBusyTicks 1)
            return(t)
        )
        ccBridgeBusyTicks = 0
        unless( isFile(ccBridgePath("req.il"))
            ccBridgePosted = nil
            ccBridgePostedTicks = 0
            return(t)
        )
        when( ccBridgeIsStale() return(t))
        when( ccBridgePosted
            ccBridgePostedTicks = plus(ccBridgePostedTicks 1)
            unless( zerop(mod(ccBridgePostedTicks 15)) return(t))
        )
        when( greaterp(ccBridgeClaimFails 10)
            unless( zerop(mod(ccBridgeTick 10)) return(t))
        )
        ccBridgePosted = t
        axlShellPost("ccbridge")
        return(t)
    )
)

/* Timer callback. A timer that is not ccBridgeTimerId removes itself. Inputs: window, timerId, elapsed. Returns: t */
defun( ccBridgePoll2 (window timerId elapsed)
    prog( ()
        unless( eq(timerId ccBridgeTimerId)
            errset(axlUIWTimerRemove(timerId))
            return(t)
        )
        unless( errset(ccBridgePollBody()) ccBridgeLastErr = ccBridgeErrText())
        return(t)
    )
)

/* v1 callback name, so a v1 timer that survives an in-session upgrade runs the v2 tick. Inputs: window, timerId, elapsed. Returns: t */
defun( ccBridgePoll (window timerId elapsed)
    ccBridgePoll2(window timerId elapsed)
)

/* Removes the poll timer. Timer-safe. Inputs: none. Returns: t */
defun( ccBridgeStopTimer ()
    prog( ()
        when( ccBridgeTimerId
            errset(axlUIWTimerRemove(ccBridgeTimerId))
            ccBridgeTimerId = nil
        )
        return(t)
    )
)

/* Modification time of poller.state, the owner's heartbeat. Timer-safe. Inputs: none. Returns: time, or nil when there is no such file */
defun( ccBridgeStateTime ()
    car(errset(fileTimeModified(ccBridgePath("poller.state"))))
)

/* Cancels the retry after a refused load. Timer-safe. Inputs: none. Returns: t */
defun( ccBridgeRetryStop ()
    prog( ()
        when( ccBridgeRetryId
            errset(axlUIWTimerRemove(ccBridgeRetryId))
            ccBridgeRetryId = nil
        )
        return(t)
    )
)

/* One retry tick, file I/O and axlShellPost only. Gives up when the owner's heartbeat moves or after 20 ticks; posts ccbridgewatch once owner.lock is gone or can be deleted. Inputs: none. Returns: t */
defun( ccBridgeRetryBody ()
    prog( (ccb2_lock)
        ccBridgeRetryCount = plus(ccBridgeRetryCount 1)
        unless( equal(ccBridgeStateTime() ccBridgeRetryBase)
            ccBridgeRetryStop()
            axlMsgPut("ccbridge: the other Allegro is running and keeps the IO directory; this one stays unarmed")
            return(t)
        )
        ccb2_lock = ccBridgePath("owner.lock")
        when( isFile(ccb2_lock) errset(deleteFile(ccb2_lock)))
        unless( isFile(ccb2_lock)
            ccBridgeRetryStop()
            axlShellPost("ccbridgewatch")
            return(t)
        )
        unless( lessp(ccBridgeRetryCount 20)
            ccBridgeRetryStop()
            axlMsgPut("ccbridge: the IO directory still has an owner; type ccbridgewatch here once the other Allegro is closed")
        )
        return(t)
    )
)

/* Retry timer callback. A timer that is not ccBridgeRetryId removes itself. Inputs: window, timerId, elapsed. Returns: t */
defun( ccBridgeRetryTick (ccb2_window ccb2_timerId ccb2_elapsed)
    prog( ()
        unless( eq(ccb2_timerId ccBridgeRetryId)
            errset(axlUIWTimerRemove(ccb2_timerId))
            return(t)
        )
        errset(ccBridgeRetryBody())
        return(t)
    )
)

/* After a refused load: tries again every 3 s for a minute, for a restart while the old Allegro is still closing. Inputs: none. Returns: t */
defun( ccBridgeRetryStart ()
    prog( ()
        ccBridgeRetryStop()
        ccBridgeRetryCount = 0
        ccBridgeRetryBase = ccBridgeStateTime()
        ccBridgeRetryId = car(errset(axlUIWTimerAdd(nil 3000 nil 'ccBridgeRetryTick)))
        return(t)
    )
)

/* Leaves this session unarmed after ccBridgeOwn failed, with one console line. ccBridgeExec never acquires after this. Inputs: none. Returns: nil */
defun( ccBridgeRefused ()
    prog( ()
        ccBridgeStopTimer()
        ccBridgeMayAcquire = nil
        if( isFile(ccBridgePath("owner.lock")) then
            axlMsgPut("ccbridge: another Allegro owns the IO directory, this one is not armed; see allegro_status. To switch, type ccbridgeunwatch there and ccbridgewatch here")
        else
            axlMsgPut("ccbridge: could not take the IO directory %s, this Allegro is not armed; type ccbridgewatch to try again" ccBridgeDir)
        )
        return(nil)
    )
)

/* Takes the IO directory if this session does not own it yet, and starts timer based polling. A user typing ccbridgewatch always gets a fresh try. Inputs: none. Returns: t, or nil without a usable IO directory or when another Allegro owns it */
defun( ccBridgeWatch ()
    prog( ()
        unless( ccBridgeEnsureDir() return(ccBridgeNoDir()))
        ccBridgeReleasePending = nil
        when( and( ccBridgeTimerId ccBridgeOwns()) return(t))
        ; Owned but not armed (acquired by ccBridgeExec, or ccbridgeunwatch not
        ; finished yet): a waiting req.il is meant for this session, keep it.
        unless( ccBridgeOwns()
            unless( ccBridgeOwn() return(ccBridgeRefused()))
            axlMsgPut("ccbridge: this Allegro now owns the IO directory")
            ccBridgeTakeover()
        )
        ccBridgeRetryStop()
        unless( ccBridgeTimerId ccBridgeTimerId = axlUIWTimerAdd(nil 700 nil 'ccBridgePoll2))
        axlMsgPut("ccbridge: watch started (700 ms)")
        errset(ccBridgeWriteState("armed"))
        return(t)
    )
)

/* Last step of ccbridgeunwatch: the stopped state, then the release. Inputs: none. Returns: t */
defun( ccBridgeFinishRelease ()
    prog( ()
        ccBridgeReleasePending = nil
        errset(ccBridgeWriteState("stopped"))
        ccBridgeRelease()
        return(t)
    )
)

/* Stops timer based polling and gives the IO directory up; inside a request, only once that request is answered. Only the ccbridgeunwatch command calls this. Inputs: none. Returns: t */
defun( ccBridgeUnwatch ()
    prog( ()
        ccBridgeRetryStop()
        ccBridgeStopTimer()
        ccBridgeMayAcquire = nil
        axlMsgPut("ccbridge: watch stopped")
        if( ccBridgeBusy then
            ccBridgeReleasePending = ccBridgeOwns()
        else
            ccBridgeFinishRelease()
        )
        return(t)
    )
)

unless( ccBridgeEnsureDir() ccBridgeNoDir())

axlCmdRegister("ccbridge" 'ccBridgeExec ?cmdType "general")
axlCmdRegister("ccbridgex" 'ccBridgeExec ?cmdType "interactive")
axlCmdRegister("ccbridgewatch" 'ccBridgeWatch ?cmdType "general")
axlCmdRegister("ccbridgeunwatch" 'ccBridgeUnwatch ?cmdType "general")
axlCmdRegister("ccbridgereset" 'ccBridgeReset ?cmdType "general")

axlMsgPut("ccbridge loaded (v2) - commands: ccbridge ccbridgex ccbridgewatch ccbridgeunwatch ccbridgereset")

/*  Auto-start the poller at load time, gated per user and machine on a marker
    file.

    ccbridge executes ANY SKILL file dropped into req.il, so the polling loop
    must not be armed on machines whose owner did not ask for it.  Opt in by
    creating an empty file named "enable" in ccBridgeDir.  Without the marker
    nothing below runs: no ownership, no sweep, no stale handling, no state
    file.

    With it, only the session that gets the ownership sweeps, discards and
    arms.  A req.il present at load time is stale by construction and is never
    run (see ccBridgeTakeover); the poller arms even when that file cannot be
    deleted, because an unarmed poller cannot recover by itself.  Reloading
    this file in the owner does the same again and keeps its timer. */
when( and( ccBridgeDir isFile(ccBridgePath("enable")))
    ccBridgeMayAcquire = nil
    if( ccBridgeOwn() then
        ccBridgeTakeover()
        if( and( errset(ccBridgeWatch()) ccBridgeTimerId) then
            axlMsgPut("ccbridge: auto-watch armed (enable marker present)")
        else
            axlMsgPut("ccbridge: auto-watch FAILED; run ccbridgewatch manually")
        )
    else
        ccBridgeRefused()
        ccBridgeRetryStart()
    )
)
t
