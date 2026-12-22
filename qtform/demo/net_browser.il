;=============================================================================
; net_browser.il - demo for qtform.il: a Qt Designer form that filters the
; design's nets while you type and highlights the ones you select.
;
;   qtfHome = "<qtform folder>"          ; forward slashes, e.g. ".../qtform"
;   qtfPython = "<python.exe path>"      ; only if python is not on PATH
;   load(strcat(qtfHome "/qtform.il"))
;   load(strcat(qtfHome "/demo/net_browser.il"))
;   qtnets            (Allegro command; qtnetspoll uses the timer mode)
;
; From a ccbridge request, open it with axlShellPost("qtnets") instead of
; calling nbOpen() directly: see "Do not call qtfOpen ..." in qtform.il.
;
; Filter: plain text matches anywhere in the name; with * it is an anchored
; wildcard (GND* = starts with GND). Case-insensitive.
;=============================================================================

unless(boundp('nbMaxShown) nbMaxShown = 2000)
unless(boundp('nbForm) nbForm = nil)
unless(boundp('nbLogFile) nbLogFile = nil)   ; set to a file path to log the pipe

/* Opens the net browser, or raises it when already open. Inputs: mode ('handler or 'poll, optional). Returns: t */
defun( nbOpen (@optional (mode 'handler))
    if( qtfIsOpen(nbForm)
        qtfRaise(nbForm)
        nbForm = qtfOpen(strcat(qtfHome "/demo/net_browser.ui") 'nbCallback
                         ?mode mode ?logFile nbLogFile)
    )
    t
)

/* Opens the net browser in timer (poll) mode. Inputs: none. Returns: t */
defun( nbOpenPoll () nbOpen('poll))

/* qtform callback for the net browser. Inputs: form (record). Returns: ignored */
defun( nbCallback (form)
    case( form->curEvent
        ("ready"
            form->autoHl = t
            nbLoadNets(form)
            nbApplyFilter(form ""))
        ("event"
            nbOnEvent(form))
        (("closed" "exited")
            nbClearHighlight(form))
    )
)

/* Dispatches one widget event. Inputs: form (record). Returns: ignored */
defun( nbOnEvent (form)
    case( form->curField
        ("filter"
            nbApplyFilter(form form->curValue))
        ("nets"
            when( form->curSignal == "selectionChanged" && form->autoHl
                nbHighlight(form form->curValue)))
        ("autoHighlight"
            form->autoHl = form->curValue
            unless( form->autoHl nbClearHighlight(form)))
        ("clearHighlight"
            nbClearHighlight(form)
            qtfSetField(form "nets" nil))
        ("refresh"
            nbLoadNets(form)
            nbApplyFilter(form or(form->lastFilter "")))
        ("close"
            nbClearHighlight(form)
            qtfClose(form))
    )
)

/* Caches (UPPERCASE original) pairs of all named nets, sorted by name. Inputs: form (record). Returns: ignored */
defun( nbLoadNets (form)
    let( (names)
        names = setof(n axlDBGetDesign()->nets~>name stringp(n) && n != "")
        names = sort(names 'alphalessp)
        form->netPairs = foreach(mapcar n names list(upperCase(n) n))
        form->netCount = length(names)
    )
)

/* Splits a pattern on "*", keeping empty segments ("A*B*" -> ("A" "B" "")). Inputs: p (string). Returns: list of strings */
defun( nbSplitStar (p)
    let( (out pos)
        while( pos = nindex(p "*")
            out = cons(if( pos > 1 substring(p 1 sub1(pos)) "") out)
            p = qtfTail(p add1(pos))
        )
        reverse(cons(p out))
    )
)

/* Anchored wildcard match of an uppercase name against star segments. Inputs: name (string), segs (list of strings). Returns: t/nil */
defun( nbGlob (name segs)
    prog( (headSeg tailSeg rest endLen midLen pos nextPos)
        headSeg = car(segs)
        tailSeg = car(last(segs))
        endLen = strlen(name) - strlen(tailSeg)
        when( endLen < strlen(headSeg) return(nil))
        unless( strncmp(name headSeg strlen(headSeg)) == 0 return(nil))
        unless( tailSeg == "" || qtfTail(name add1(endLen)) == tailSeg return(nil))
        midLen = endLen - strlen(headSeg)
        rest = if( midLen > 0 substring(name add1(strlen(headSeg)) midLen) "")
        foreach( seg cdr(reverse(cdr(reverse(segs))))
            when( seg != ""
                unless( pos = nindex(rest seg) return(nil))
                nextPos = pos + strlen(seg)
                rest = qtfTail(rest nextPos)
            )
        )
        return(t)
    )
)

/* First n elements of a list. Inputs: l (list), n (integer). Returns: list */
defun( nbFirstN (l n)
    let( (out)
        for( i 1 n
            out = cons(car(l) out)
            l = cdr(l)
        )
        reverse(out)
    )
)

/* Filters the cached nets, drops the highlight and pushes the result to the form. Inputs: form (record), text (string). Returns: ignored */
defun( nbApplyFilter (form text)
    let( (pat segs pairs hits total)
        form->lastFilter = text
        pat = upperCase(or(text ""))
        pairs = form->netPairs
        hits = cond(
            ((pat == "") pairs)
            (nindex(pat "*")
                segs = nbSplitStar(pat)
                setof(p pairs nbGlob(car(p) segs)))
            (t setof(p pairs nindex(car(p) pat)))
        )
        total = length(hits)
        when( total > nbMaxShown hits = nbFirstN(hits nbMaxShown))
        ; New items arrive with no selection and no selectionChanged event,
        ; so the highlight of the old selection goes too.
        nbClearHighlight(form)
        qtfSetItems(form "nets" mapcar('cadr hits))
        qtfSetField(form "count"
            sprintf(nil "%d of %d nets%s" total form->netCount
                if( total > nbMaxShown sprintf(nil ", first %d shown" nbMaxShown) "")))
    )
)

/* Looks net dbids up by name, fresh on every call. Inputs: names (list of strings). Returns: list of dbids */
defun( nbNetDbids (names)
    setof(d foreach(mapcar n names axlDBFindByName('net n)) d)
)

/* Replaces the temporary highlight with the given nets. Inputs: form (record), names (list of strings). Returns: ignored */
defun( nbHighlight (form names)
    let( (ids)
        nbClearHighlight(form)
        ids = nbNetDbids(names)
        when( ids axlHighlightObject(ids))
        form->hl = names
        axlFlushDisplay()
        qtfSetField(form "status" sprintf(nil "highlighted %d net(s)" length(ids)))
    )
)

/* Removes the highlight this form added. Inputs: form (record). Returns: ignored */
defun( nbClearHighlight (form)
    let( (ids)
        when( form->hl
            ids = nbNetDbids(form->hl)
            when( ids axlDehighlightObject(ids))
            form->hl = nil
            axlFlushDisplay()
            qtfSetField(form "status" "")
        )
    )
)

axlCmdRegister("qtnets" 'nbOpen)
axlCmdRegister("qtnetspoll" 'nbOpenPoll)
