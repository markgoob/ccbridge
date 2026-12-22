;=============================================================================
; qtform.il - show Qt Designer (.ui) forms from Allegro SKILL
;
; The form runs in its own Python/PySide6 process (qtform_host.py), started
; with ipcBeginProcess. Both sides exchange one S-expression per line over the
; child's stdin/stdout; qtform_host.py lists the messages. docs/qtform.md has
; the usage, the traps and the verification record.
;
; Two receive modes, both verified on Allegro 17.4-2019 S024 (2026-09-16):
;   'handler  ipcBeginProcess data handler (default). The IPC SKILL reference
;             says handlers run "at the top level of SKILL"; a 17.2 forum
;             report says Allegro may not get there while idle. On 17.4 they
;             fire while Allegro sits idle, a few ms after the host writes.
;   'poll     no data handler; an axlUIWTimerAdd timer drains the pipe with
;             ipcReadProcess(cid 0) every qtfPollMs milliseconds. Callbacks
;             then run inside a timer callback, so the axlUIWTimerAdd rules
;             apply: do not open/save the design or open/close Allegro forms.
;             Keep it as the fallback if handlers stall on another release.
;
; Do not call qtfOpen while a SKILL file port is open (inside outfile/infile
; work, or inside a ccbridge request, which redirects poport to a file and
; is itself being load()ed). The child inherits those handles; the files then
; cannot be deleted or reopened until the form closes. From such a context,
; use axlShellPost("<registered command>") so the form opens afterwards.
;
; API
;   qtfOpen(t_uiFile s_callback ?mode ?python ?onTop ?debounceMs ?logFile)
;       => r_form/nil
;   qtfSetField(r_form t_field g_value)     QLineEdit/QLabel text, checked, ...
;   qtfSetItems(r_form t_field l_strings)   QListWidget / QComboBox contents
;   qtfEnable(r_form t_field g_on)
;   qtfShowField(r_form t_field g_on)
;   qtfSetTitle(r_form t_title)
;   qtfRaise(r_form)
;   qtfClose(r_form)
;   qtfIsOpen(r_form) => t/nil
;
; The callback gets the form; read form->curEvent ("ready" "event" "closed"
; "exited" "error"), form->curField, form->curSignal, form->curValue.
; Values arrive as strings, t/nil, or lists of strings (numbers as strings).
;=============================================================================

unless(boundp('qtfHome)    qtfHome = nil)       ; folder holding qtform_host.py
unless(boundp('qtfPython)  qtfPython = "python") ; full path if not on PATH
unless(boundp('qtfPollMs)  qtfPollMs = 50)
unless(boundp('qtfForms)   qtfForms = nil)
unless(boundp('qtfTimer)   qtfTimer = nil)

/* Quotes one word of a command line when it contains a space. Inputs: s (string). Returns: string */
defun( qtfQuoteArg (s)
    if( nindex(s " ") sprintf(nil "\"%s\"" s) s)
)

/* Rest of a string from a 1-based position. Inputs: s (string), start (integer). Returns: string, "" past the end */
defun( qtfTail (s start)
    if( start <= strlen(s) substring(s start) "")
)

/* Encodes a SKILL string as a quoted literal the host can read. Inputs: s (string). Returns: string */
defun( qtfEncodeString (s)
    prog( (parts c)
        unless( nindex(s "\\") || nindex(s "\"") || nindex(s "\n")
                || nindex(s "\r") || nindex(s "\t")
            return(strcat("\"" s "\""))
        )
        parts = list("\"")
        for( i 1 strlen(s)
            c = substring(s i 1)
            parts = cons(
                cond(
                    ((c == "\\") "\\\\")
                    ((c == "\"") "\\\"")
                    ((c == "\n") "\\n")
                    ((c == "\r") "\\r")
                    ((c == "\t") "\\t")
                    (t c)
                )
                parts
            )
        )
        return(buildString(reverse(cons("\"" parts)) ""))
    )
)

/* Encodes a value on one line for the host. Inputs: v (string, t, nil, number, symbol or list). Returns: string */
defun( qtfEncode (v)
    cond(
        (null(v) "nil")
        (eq(v t) "t")
        (stringp(v) qtfEncodeString(v))
        (listp(v) strcat("(" buildString(mapcar('qtfEncode v) " ") ")"))
        (numberp(v) sprintf(nil "%L" v))
        (symbolp(v) qtfEncodeString(get_pname(v)))
        (t qtfEncodeString(sprintf(nil "%L" v)))
    )
)

/* Finds the open form for a child process. Inputs: cid (ipc child id). Returns: form record or nil */
defun( qtfFind (cid)
    car(setof(f qtfForms eq(f->cid cid)))
)

/* Marks a form closed and drops it from the registry. Inputs: form (record). Returns: t/nil */
defun( qtfForget (form)
    form->open = nil
    qtfForms = setof(f qtfForms !eq(f form))
    unless( exists(f qtfForms eq(f->mode 'poll)) qtfStopTimer())
)

/* Tells whether a form is still open. Inputs: form (record or nil). Returns: t/nil */
defun( qtfIsOpen (form)
    and(form form->open t)
)

/* Writes one message line to the host. Inputs: form (record), msg (list). Returns: t/nil */
defun( qtfSend (form msg)
    when( qtfIsOpen(form)
        ipcWriteProcess(form->cid strcat(qtfEncode(msg) "\n"))
    )
)

/* Sets a widget value. Inputs: form (record), field (string), value (any). Returns: t/nil */
defun( qtfSetField (form field value) qtfSend(form list("set" field value)))
/* Replaces list or combo box items. Inputs: form (record), field (string), items (list of strings). Returns: t/nil */
defun( qtfSetItems (form field items) qtfSend(form list("items" field items)))
/* Enables or disables a widget. Inputs: form (record), field (string), on (t/nil). Returns: t/nil */
defun( qtfEnable (form field on)      qtfSend(form list("enable" field and(on t))))
/* Shows or hides a widget. Inputs: form (record), field (string), on (t/nil). Returns: t/nil */
defun( qtfShowField (form field on)   qtfSend(form list("visible" field and(on t))))
/* Sets the window title. Inputs: form (record), title (string). Returns: t/nil */
defun( qtfSetTitle (form title)       qtfSend(form list("title" title)))
/* Brings the window to the front. Inputs: form (record). Returns: t/nil */
defun( qtfRaise (form)                qtfSend(form list("raise")))

/* Closes the form from SKILL. Inputs: form (record). Returns: t/nil */
defun( qtfClose (form)
    when( qtfIsOpen(form)
        qtfSend(form list("close"))
        qtfForget(form)
    )
)

/* Runs the user callback; an error there must not break the IPC loop. Inputs: form (record). Returns: t/nil */
defun( qtfCall (form)
    when( form->callback
        unless( errset(funcall(form->callback form) t)
            printf("qtform: callback %L signalled an error\n" form->callback)
        )
    )
)

/* Handles one complete line from the host. Inputs: form (record), line (string). Returns: ignored */
defun( qtfHandleLine (form line)
    let( (forms msg kind n)
        n = strlen(line)
        when( n > 0 && substring(line n 1) == "\r"
            line = if( n > 1 substring(line 1 sub1(n)) "")
        )
        forms = car(errset(linereadstring(line) nil))
        msg = if( listp(car(forms)) car(forms) forms)
        kind = car(msg)
        form->curField = nil
        form->curSignal = nil
        form->curValue = nil
        cond(
            (!stringp(kind)
                when( line != "" printf("qtform: unreadable line from host: %s\n" line)))
            ((kind == "event")
                form->curEvent = "event"
                form->curField = nth(1 msg)
                form->curSignal = nth(2 msg)
                form->curValue = nth(3 msg)
                qtfCall(form))
            ((kind == "ready")
                form->hostPid = nth(1 msg)
                form->curEvent = "ready"
                qtfCall(form))
            ((kind == "closed")
                qtfForget(form)
                form->curEvent = "closed"
                qtfCall(form))
            ((kind == "error")
                printf("qtform: host error: %s\n" nth(1 msg))
                form->curEvent = "error"
                form->curValue = nth(1 msg)
                qtfCall(form))
            (t printf("qtform: unknown message %L\n" msg))
        )
    )
)

/* Splits buffered pipe data into lines and keeps a partial last line. Inputs: form (record), data (string). Returns: ignored */
defun( qtfFeed (form data)
    let( (buf pos)
        buf = strcat(or(form->buf "") data)
        while( pos = nindex(buf "\n")
            form->buf = qtfTail(buf add1(pos))
            qtfHandleLine(form if( pos > 1 substring(buf 1 sub1(pos)) ""))
            buf = or(form->buf "")
        )
        form->buf = buf
    )
)

/*  ipcReadProcess(cid 0) returns "" -- not nil -- while the child is alive
    and silent; nil only once it has exited (measured on 17.4-2019 S024).
    The first version looped until nil and froze Allegro at 100% CPU with no
    way to interrupt it, so the loop is bounded as well.  */
/* Reads whatever the host has written so far. Inputs: form (record). Returns: ignored */
defun( qtfDrain (form)
    let( (data (n 0))
        while( n < 50
               && (data = ipcReadProcess(form->cid 0))
               && data != ""
            qtfFeed(form data)
            n = n + 1
        )
    )
)

/* ipcBeginProcess stdout handler ('handler mode). Inputs: cid (ipc child id), data (string). Returns: ignored */
defun( qtfDataHandler (cid data)
    let( (form)
        when( form = qtfFind(cid) qtfFeed(form data))
    )
)

/* ipcBeginProcess stderr handler; echoes host errors to the console. Inputs: cid (ipc child id), data (string). Returns: ignored */
defun( qtfErrHandler (cid data)
    printf("qtform[stderr]: %s" data)
    unless( nindex(data "\n") printf("\n"))
)

/* ipcBeginProcess exit handler; reports "exited" unless the form already closed. Inputs: cid (ipc child id), status (integer). Returns: ignored */
defun( qtfPostHandler (cid status)
    let( (form)
        when( form = qtfFind(cid)
            when( eq(form->mode 'poll) qtfDrain(form))
            when( form->open
                qtfForget(form)
                form->curEvent = "exited"
                form->curField = nil
                form->curSignal = nil
                form->curValue = status
                qtfCall(form)
            )
        )
    )
)

/* Poll timer callback for 'poll mode forms. Inputs: window, timerId, elapsed (axlUIWTimerAdd callback). Returns: ignored */
defun( qtfTimerCB (window timerId elapsed)
    foreach( form qtfForms
        when( eq(form->mode 'poll) && form->open qtfDrain(form))
    )
)

/* Starts the shared poll timer once. Inputs: none. Returns: timer id or nil */
defun( qtfStartTimer ()
    unless( qtfTimer qtfTimer = axlUIWTimerAdd(nil qtfPollMs nil 'qtfTimerCB))
)

/* Stops the shared poll timer. Inputs: none. Returns: t/nil */
defun( qtfStopTimer ()
    when( qtfTimer
        axlUIWTimerRemove(qtfTimer)
        qtfTimer = nil
    )
)

/* Starts the host process for a .ui file. Inputs: uiFile (string), callback (symbol), keys mode/python/onTop/debounceMs/logFile. Returns: form record or nil */
procedure( qtfOpen(uiFile callback @key (mode 'handler) (python qtfPython)
                   (onTop nil) (debounceMs 80) (logFile nil))
    prog( (host cmd cid form)
        unless( stringp(qtfHome)
            printf("qtform: set qtfHome to the folder with qtform_host.py\n")
            return(nil)
        )
        host = strcat(qtfHome "/qtform_host.py")
        unless( isFile(host)  printf("qtform: missing %s\n" host)  return(nil))
        unless( isFile(uiFile) printf("qtform: missing %s\n" uiFile) return(nil))
        cmd = sprintf(nil "%s -u %s %s --debounce-ms %d%s%s"
            qtfQuoteArg(python) qtfQuoteArg(host) qtfQuoteArg(uiFile)
            debounceMs if( onTop " --on-top" "")
            if( logFile strcat(" --log " qtfQuoteArg(logFile)) ""))
        form = list(nil 'cid nil 'buf "" 'callback callback 'mode mode
                    'open nil 'uiFile uiFile)
        ; Handlers only run once this evaluation returns, so registering the
        ; form right after ipcBeginProcess cannot miss the first message.
        cid = car(errset(
            if( eq(mode 'poll)
                ipcBeginProcess(cmd "" nil 'qtfErrHandler 'qtfPostHandler)
                ipcBeginProcess(cmd "" 'qtfDataHandler 'qtfErrHandler 'qtfPostHandler)
            )
            t
        ))
        unless( cid printf("qtform: ipcBeginProcess failed: %s\n" cmd) return(nil))
        form->cid = cid
        form->open = t
        qtfForms = cons(form qtfForms)
        when( eq(mode 'poll) qtfStartTimer())
        return(form)
    )
)
