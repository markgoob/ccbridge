"""MCP stdio server exposing a live Allegro PCB Editor / APD session to Claude Code.

Speaks newline-delimited JSON-RPC on stdin/stdout with no third-party
dependencies. All real work is delegated to allegro_eval, which drives the
ccbridge.il SKILL side through allegro_sendcmd.

Register with (<repo> is the folder holding this file):
    claude mcp add allegro -- python <repo>/mcp_server.py
"""

from __future__ import annotations

import atexit
import json
import os
import re
import signal
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import allegro_eval  # noqa: E402
import bridge_io  # noqa: E402
import cadence  # noqa: E402
import cookbook  # noqa: E402
from allegro_eval import (  # noqa: E402
    STATUS_PROBE,
    BridgeError,
    evaluate,
    find_sendcmd,
)
from sendcmd import send as send_command  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
API_INDEX = os.path.join(HERE, "api_index.json")
USAGE_INDEX = os.path.join(HERE, "usage_index.json")

# Cadence ships a per-function reference next to the SKILL examples. It is
# version-matched to the installed release, so it is preferred over any
# printed manual.
#
# allegro_guide reads optional Markdown manuals from a folder the user fills:
# CCBRIDGE_GUIDE_DIR, or docs/local/ in this repository when the variable is
# unset. Nothing ships there and the folder is not tracked. Typical contents
# are the batch-program reference batchdoc.py builds from the installed
# share/pcb/batchhelp folder, and the user's own Markdown copies of Cadence
# references. Every *.md file is one book; "## " and "### " headings start
# sections, and a section runs to the next heading of the same or a higher
# level. The batch reference documents EXECUTABLES, not axl* functions, so it
# has no allegro_api backstop; confirm a flag with <tool> -help.
GUIDE_ENV = "CCBRIDGE_GUIDE_DIR"
GUIDE_DEFAULT = os.path.join(HERE, "docs", "local")
GUIDE_MARKERS = ("## ", "### ")
GUIDE_SECTION_CAP = 12000

# Cadence's generic SKILL language manual comes from the DFII lineage and still
# mentions interprocess communication, so a reader of a supplied copy will
# meet the ipc* family there. The answer lives here.
#
# This answer has been corrected twice. It first said the names were absent;
# probing a live 23.1 session on 2026-08-21 found all 16 bound. It then said
# the family was bound but undocumented; the DFII IPC SKILL reference actually
# ships with
# the 17.4 install, and on 2026-09-16/17 ipcBeginProcess,
# ipcReadProcess and ipcWriteProcess were used for real on 17.4 (docs/qtform.md).
# The intercept stands on the one reason that survived both: ipc* runs from
# Allegro to a child process, and a bridge has to reach into Allegro.
# The (?!ipcspec) guard keeps the real axlIPCSpec* family (IPC-2581 export /
# import) reachable by substring: "IPCSpec" must still hit the symbol index.
PHANTOM_RE = re.compile(r"^((?!ipcspec)ipc[A-Za-z]|hi(Begin|Close|Skill|Read|Write|Kill))", re.I)
PHANTOM_ANSWER = (
    "NOT A BRIDGE CHANNEL -- ipc* was verified working in Allegro 17.4, but only "
    "from Allegro to a child process. The ipc* family is Cadence Design Framework II (Virtuoso) "
    "SKILL: the names are bound in running sessions (all 16 probed on SPB 23.1, "
    "2026-08-21), the DFII IPC SKILL reference ships with "
    "the 17.4 install in its documentation folder, and "
    "ipcBeginProcess / ipcReadProcess / ipcWriteProcess were verified on 17.4 by "
    "qtform (docs/qtform.md). The official Allegro X 25.1 SKILL Reference still "
    "documents none of them. Use them only to let Allegro spawn and talk to a "
    "child -- read docs/qtform.md first: ipcReadProcess(cid 0) returns \"\" (not "
    "nil) when the child is alive but has no output ready, and a child started inside a ccbridge request "
    "inherits that request's open files (with ccbridge.il v1 this stopped the poller; "
    "v2 only delays deleting them), so start it with axlShellPost. A "
    "bridge needs the other direction, 'outside reaches into a running Allegro'. "
    "The hi* process names are not verified here at all. Note that Cadence's generic "
    "SKILL language manual, if you supplied a copy to allegro_guide, inherits DFII "
    "text mentioning IPC. See docs/why-not-ipc.md. "
    "Allegro's in-session equivalents: axlCmdRegister / axlShellPost / "
    "axlUIWTimerAdd; axlRunBatchDBProgram to spawn a batch program."
)


DOC_ROOT = cadence.find(cadence.DOC)
# QIR = quarterly incremental release notes. CHANGE/NEW entries are an archive
# of past API changes, not "changed in this release". When a CHANGE page exists
# it is NEWER than the FUNCS page (e.g. axlCmdRegister's ?undo only appears in
# the CHANGE version).
# Joined onto the one DOC_ROOT rather than looked up separately, so all three
# come from the same install. join() on an empty root yields a RELATIVE path
# that resolves against the CWD, so an undiscovered tree stays empty instead of
# becoming a stray directory that happens to be named FUNCS.
def _doc_dir(*parts: str) -> str:
    return os.path.join(DOC_ROOT, *parts) if DOC_ROOT else ""


DOC_DIRS = {
    "reference": _doc_dir("FUNCS"),
    "changed": _doc_dir("QIR", "CHANGE"),
    "new": _doc_dir("QIR", "NEW"),
}
# Name the tree actually being read. A hard-coded release had every page claim
# 23.1 no matter which install answered.
DOC_LABEL = cadence.release(cadence.DOC) or "no install found"
# Coverage is release-specific -- 833 pages on 17.4, 858 on 23.1 -- so the
# "no page for this symbol" answer measures the tree instead of quoting one.
DOC_PAGES = cadence.count(cadence.FUNCS)

SERVER_INFO = {"name": "allegro", "version": "0.1.0"}
DEFAULT_PROTOCOL = "2024-11-05"

TOOLS = [
    {
        "name": "allegro_eval",
        "description": (
            "Evaluate Cadence SKILL code inside the running Allegro PCB Editor / APD "
            "session and return its value plus any printf output. The value of the "
            "last expression is returned, serialised with %L. Both queries and "
            "database edits work; wrap edits in axlDBTransactionStart / "
            "axlDBTransactionCommit."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "code": {"type": "string", "description": "SKILL code, C-syntax."},
                "timeout": {"type": "number", "default": 30},
                "design": {
                    "type": "string",
                    "description": (
                        "Optional: the design this code is meant for, as a file name "
                        "(board.brd) or a full path. The code runs only if that design is "
                        "open; otherwise the answer is NOT RUN and names the open one. Give "
                        "it for every edit when more than one design may be open."),
                },
            },
            "required": ["code"],
        },
    },
    {
        "name": "allegro_command",
        "description": (
            "Best effort: hand one raw Allegro PCB Editor console command (for example "
            "'zoom fit') to allegro_sendcmd.exe, which exits 0 whether or not Allegro acts "
            "on it; on Allegro 17.4 it has been seen to do nothing. Returns no value. To go "
            "through the polled bridge instead, use allegro_eval with "
            "axlShellPost(\"<command>\"): it runs once Allegro is idle, but still returns "
            "only t and command errors go to the journal, so check the effect afterwards."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {"command": {"type": "string"}},
            "required": ["command"],
        },
    },
    {
        "name": "allegro_cookbook",
        "description": (
            "Verified Allegro SKILL recipes and the gotchas behind them: creating and "
            "editing shapes, lines, clines, vias, selection and enumeration, deleting, "
            "reports, constraint manager / csets, DRC parsing, pure-SKILL language traps "
            "(cond / cons / outfile), spawning Allegro batch programs, bulk-operation "
            "performance, building package symbols headless, and padstacks (the "
            "DEFAULT_INTERNAL trap). Traps from field notes, each tagged with its date and "
            "evidence level (measured, observed once, vendor docs or inferred): "
            "format strings (print), dbid invalidation by GUI timers and waits (dbid), "
            "what rollback does not undo (rollback), placement, geometry, cross-section "
            "layers, highlight and cross-probe, text blocks and clppaste, forms and FORM "
            "scripts, axlShellPost and timers (shellpost), driving the GUI from outside, "
            "launching Allegro, allegro.ilinit and startup sync, environment, child "
            "processes, techfile/dcfx, artwork/PDF/DXF output, downrev, and SKILL test "
            "harnesses. Two-layer board flows measured headless on 17.2: SPECCTRA batch "
            "autorouting (specctra), JLC two-layer DFM rules (dfm), and the JLC impedance "
            "calculator settings (impedance); static IR drop with Sigrity PowerDC in batch (pdn); "
            "trace impedance with the Sigrity SPEED2000 Trace Check in batch (si); "
            "cleaning redundant route jogs by rebuilding whole clines under a DRC-gated "
            "transaction (jog); clipping footprint silkscreen to the fab's clearance and "
            "checking it on the Gerbers (silk). "
            "Call with no topic to list topics. READ topic='basics' BEFORE "
            "writing any SKILL that touches the database -- it covers dbid staleness, "
            "transactions, and other traps that silently produce wrong conclusions."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "topic": {
                    "type": "string",
                    # Built from the recipe table so a new topic cannot be left out of the
                    # schema that MCP clients discover through tools/list.
                    "description": "Topic key: " + ", ".join(["basics", *cookbook.RECIPES]) + ".",
                },
            },
        },
    },
    {
        "name": "allegro_api",
        "description": (
            "Look up whether an axl* SKILL function exists in this Allegro release and "
            "what its real argument list is. Give an exact name for a live signature "
            "(probed with arglist in the running session), or a substring to search the "
            "symbol index (api_index.json, built from the running session by "
            "'python indexer.py --api-index'; when it is missing the answer says so). "
            "Use this instead of trusting a printed reference or memory -- several "
            "documented names no longer exist and many plausible ones never did."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "pattern": {
                    "type": "string",
                    "description": "Exact function name, or a substring such as 'Shape' or 'DRC'.",
                },
            },
            "required": ["pattern"],
        },
    },
    {
        "name": "allegro_doc",
        "description": (
            "Read Cadence's official reference page for one axl* function -- synopsis, "
            "argument meanings, return values, caveats and worked examples -- from the "
            "DOC/FUNCS set shipped with the installed release, plus any newer QIR "
            "CHANGE/NEW note for it (the CHANGE page supersedes the FUNCS page when "
            "both exist). This is the most authoritative source available; prefer it "
            "over any printed manual whenever the exact semantics of an argument matter."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "Exact function name, e.g. axlCNSSetSpacing."},
            },
            "required": ["name"],
        },
    },
    {
        "name": "allegro_guide",
        "description": (
            "Read a section from Markdown manuals you supply. Nothing is bundled: the "
            "manuals live in the folder named by the CCBRIDGE_GUIDE_DIR environment "
            "variable (default docs/local in the ccbridge folder), one .md file per "
            "book, with '## ' and '### ' headings as sections. Typical contents: the "
            "batch-program command-line reference that batchdoc.py builds from the "
            "installed share/pcb/batchhelp folder (use it to build the t_cmdFmt string "
            "for axlRunBatchDBProgram), and your own Markdown copies of Cadence SKILL "
            "references. Exact name returns the whole section; substring lists matching "
            "section titles. When the folder holds no manual, the answer explains how to "
            "supply one. A supplied manual may predate the installed release -- for "
            "anything version-sensitive, cross-check with allegro_doc or allegro_api. "
            "The batch reference documents executables, not axl* functions, so "
            "allegro_api cannot vouch for them; confirm a flag with '<tool> -help' when "
            "it matters."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "name": {"type": "string",
                         "description": "Section/function name, e.g. axlPolyOperation or makeTable."},
            },
            "required": ["name"],
        },
    },
    {
        "name": "allegro_lib",
        "description": (
            "Search your own Allegro SKILL libraries (the folders named by "
            "CCBRIDGE_LIB_APD and CCBRIDGE_LIB_PCB) and the Cadence SKILL examples, as "
            "indexed by 'python indexer.py --stats' into usage_index.json, for an "
            "existing helper before writing a new one. "
            "Returns where each defun/procedure is defined and where it is called. "
            "Check here first -- reusing an existing helper beats reinventing it."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "pattern": {
                    "type": "string",
                    "description": "Function-name substring, e.g. 'stackup', 'via', 'json'.",
                },
            },
            "required": ["pattern"],
        },
    },
    {
        "name": "allegro_status",
        "description": (
            "Report whether Allegro is running, which release, which IO directory the "
            "bridge uses, which Allegro owns it (only the owner runs requests), and "
            "whether the ccbridge SKILL side is loaded and responding."
        ),
        "inputSchema": {"type": "object", "properties": {}},
    },
]


def tool_eval(args: dict) -> str:
    res = evaluate(args["code"], timeout=float(args.get("timeout", 30)),
                   design=args.get("design"))
    parts = [f"status: {res['status']}"]
    if res["output"].strip():
        parts.append("--- output ---\n" + res["output"].rstrip())
    parts.append("--- result ---\n" + res["result"])
    if res.get("warnings"):
        parts.append("--- warnings ---\n" + "\n".join(res["warnings"]))
    if res["status"] != "ok":
        parts.append(
            "\nNote: request-file line N maps to your code line N-2 "
            "(the bridge prepends a 2-line wrapper)."
        )
    return "\n".join(parts)


def tool_command(args: dict) -> str:
    send_command(args["command"])
    return f"handed to allegro_sendcmd (not confirmed): {args['command']}"


def tool_cookbook(args: dict) -> str:
    topic = (args.get("topic") or "").strip()
    return cookbook.render(topic) if topic else cookbook.topics()


def load_symbols() -> tuple[list[str], str]:
    with open(API_INDEX, "r", encoding="utf-8-sig") as fh:
        data = json.load(fh)
    return data["symbols"], data.get("release", "unknown")


API_INDEX_HOWTO = (
    "Build it once per Allegro release: with Allegro open and the bridge "
    "responding (allegro_status), run\n"
    "  python indexer.py --api-index\n"
    "from the ccbridge folder (add --iodir <dir> if the bridge IO directory is "
    "not the default). It asks the running session for listFunctions(\"^axl\") "
    "and writes api_index.json next to mcp_server.py. Until then, allegro_doc "
    "reads the installed reference page and allegro_eval with getd('name) tells "
    "whether a function is bound.")


def tool_api(args: dict) -> str:
    pattern = args["pattern"].strip()
    if PHANTOM_RE.match(pattern):
        return PHANTOM_ANSWER
    # No index, no live call: a probe could only confirm names the caller
    # already typed, and the answer would read like a verified lookup.
    try:
        symbols, release = load_symbols()
    except FileNotFoundError:
        return f"api_index.json not found ({API_INDEX}). {API_INDEX_HOWTO}"
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return (f"api_index.json could not be read ({type(exc).__name__}: {exc}). "
                f"Rebuild it. {API_INDEX_HOWTO}")
    if not isinstance(symbols, list):
        return f"api_index.json has no symbol list. Rebuild it. {API_INDEX_HOWTO}"

    lower = pattern.lower()
    exact = [s for s in symbols if s.lower() == lower]
    matches = exact or [s for s in symbols if lower in s.lower()]

    if not matches:
        return (f"no axl* symbol matching {pattern!r} in the {release} index "
                f"({len(symbols)} symbols). It may still exist as a SKILL-level "
                f"function; try allegro_eval with getd('name).")

    # Live-probe signatures when the result set is small enough to be useful.
    probe = matches[:12]
    names = " ".join(f"'{n}" for n in probe)
    code = (f"foreach( s list({names})\n"
            f"    f = getd(s)\n"
            f"    a = errset(arglist(f))\n"
            f'    printf("%-30s %L\\n" s if(f if(a car(a) "<builtin, no arglist>") "NOT CALLABLE"))\n'
            f")\n'ok")
    try:
        res = evaluate(code, timeout=25)
        live = res["output"].rstrip()
    except BridgeError as exc:
        live = f"(live probe unavailable: {exc})"

    head = f"{len(matches)} match(es) in {release} index"
    if len(matches) > len(probe):
        head += f"; showing live signatures for the first {len(probe)}"
        head += "\nall matches: " + " ".join(matches)

    # How the indexed libraries (yours plus the Cadence examples) actually call
    # these, which beats any doc example.
    usage = load_usage().get("api", {})
    seen = []
    for name in probe:
        e = usage.get(name)
        if not e:
            continue
        seen.append(f"  {name}  — {e['count']} call(s) in {'/'.join(e['libs'])}")
        seen += format_sites(e["sites"], 3)
    tail = "\n\n已建索引的 library 裡的呼叫方式：\n" + "\n".join(seen) if seen else \
        "\n\n（已建索引的 library 裡沒有這些 API 的使用紀錄）"

    return f"{head}\n\n{live}{tail}"


def load_usage() -> dict:
    try:
        with open(USAGE_INDEX, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def format_sites(sites: list, limit: int = 4) -> list[str]:
    return [f"    {s['lib']}/{s['file']}:{s['line']}  {s['text']}" for s in sites[:limit]]


def guide_dir() -> str:
    """The folder allegro_guide reads; read at call time so a change applies at once."""
    return os.environ.get(GUIDE_ENV) or GUIDE_DEFAULT


def guide_books(directory: str) -> list[tuple[str, str]]:
    """[(book, path)] for every *.md file directly in `directory`; [] if it is absent."""
    try:
        names = sorted(os.listdir(directory))
    except OSError:
        return []
    return [(os.path.splitext(n)[0], os.path.join(directory, n)) for n in names
            if n.lower().endswith(".md") and os.path.isfile(os.path.join(directory, n))]


def _heading(line: str) -> int:
    """Heading level for a section marker line ("## " -> 2, "### " -> 3), else 0."""
    for marker in GUIDE_MARKERS:
        if line.startswith(marker):
            return len(marker) - 1
    return 0


_guide_cache: tuple | None = None   # (signature, entries)


def guide_index() -> list:
    """[(book, title, start_line, end_line, lines)] for every section heading.

    Cached against the folder's file names, sizes and modification times, so
    manuals added while the server runs are picked up on the next call.
    """
    global _guide_cache
    books = guide_books(guide_dir())
    signature = []
    for book, path in books:
        try:
            st = os.stat(path)
        except OSError:
            continue
        signature.append((path, st.st_size, st.st_mtime_ns))
    signature = tuple(signature)
    if _guide_cache is not None and _guide_cache[0] == signature:
        return _guide_cache[1]
    entries = []
    for book, path in books:
        try:
            with open(path, "r", encoding="utf-8-sig", errors="replace") as fh:
                lines = fh.read().splitlines()
        except OSError:
            continue
        heads = [(i, _heading(ln), ln.lstrip("#").strip().rstrip("."))
                 for i, ln in enumerate(lines) if _heading(ln)]
        for n, (i, level, title) in enumerate(heads):
            end = next((j for j, lv, _ in heads[n + 1:] if lv <= level), len(lines))
            entries.append((book, title, i, end, lines))
    _guide_cache = (signature, entries)
    return entries


def guide_missing_text(directory: str) -> str:
    return (
        f"no manuals found in {directory}. allegro_guide reads only Markdown manuals "
        "you supply; ccbridge ships none. To add some:\n"
        "  - batch-program reference: on a machine with an SPB install, run\n"
        "      python batchdoc.py\n"
        "    from the ccbridge folder. It turns the installed share/pcb/batchhelp "
        "folder into one Markdown book in this folder (it reads the same "
        f"{GUIDE_ENV}; --src points it at another batchhelp folder).\n"
        "  - Cadence SKILL references: put your own Markdown copies here, one .md "
        "file per book, with '## ' or '### ' headings for sections.\n"
        f"Set {GUIDE_ENV} to use another folder. Meanwhile allegro_doc reads the "
        "installed per-function reference pages, allegro_api checks names against "
        "the session, and '<tool> -help' documents a batch program.")


def tool_guide(args: dict) -> str:
    query = args["name"].strip()
    low = query.lower()
    entries = guide_index()
    if not entries:
        return guide_missing_text(guide_dir())

    # Exact heading match first; titles may carry suffixes like "-- Obsolete".
    exact = [e for e in entries if e[1].lower() == low
             or e[1].lower().startswith(low + " ")]
    if exact:
        out = []
        for book, title, start, end, lines in exact[:2]:
            body = "\n".join(lines[start:end]).strip()
            if len(body) > GUIDE_SECTION_CAP:
                body = body[:GUIDE_SECTION_CAP] + f"\n...[truncated at {GUIDE_SECTION_CAP} chars]"
            out.append(f"=== {book} — {title} ===\n{body}")
        return "\n\n".join(out)

    near = [(book, title) for book, title, *_ in entries if low in title.lower()]
    if not near:
        return (f"no guide section matching {query!r}. "
                "Note a supplied manual may predate this release; use allegro_doc / "
                "allegro_api for anything version-sensitive.")
    listing = "\n".join(f"  [{book}] {title}" for book, title in near[:40])
    more = f"\n  ... and {len(near) - 40} more" if len(near) > 40 else ""
    return f"{len(near)} section(s) matching {query!r}:\n{listing}{more}"


def read_doc(directory: str, name: str) -> str | None:
    """Return a DOC page, tolerating the tree's inconsistent file-name casing."""
    if not os.path.isdir(directory):
        return None
    target = f"{name.lower()}.txt"
    for entry in os.listdir(directory):
        if entry.lower() == target:
            path = os.path.join(directory, entry)
            with open(path, "rb") as fh:
                raw = fh.read()
            for enc in ("utf-8", "cp950", "latin-1"):
                try:
                    return raw.decode(enc)
                except UnicodeDecodeError:
                    continue
            return raw.decode("latin-1", errors="replace")
    return None


def tool_doc(args: dict) -> str:
    name = args["name"].strip()
    page = read_doc(DOC_DIRS["reference"], name)
    flags = [label for label, d in DOC_DIRS.items()
             if label != "reference" and read_doc(d, name) is not None]

    if page is None:
        funcs = DOC_DIRS["reference"]
        near = []
        if os.path.isdir(funcs):
            low = name.lower()
            near = sorted(e[:-4] for e in os.listdir(funcs)
                          if low in e.lower() and e.lower().endswith(".txt"))[:15]
        extra = ("\nDid you mean: " + " ".join(near)) if near else ""
        scope = (f"{DOC_LABEL} ships {DOC_PAGES} pages, not one for "
                 "every axl* function"
                 if DOC_ROOT else
                 f"no Cadence install found under {cadence.BASE}, so no DOC tree is readable")
        return (f"no official DOC page for {name!r}. {scope}; "
                f"use allegro_api for the live signature instead.{extra}")

    head = f"official reference — {DOC_LABEL} DOC/FUNCS/{name}.txt"
    if "changed" in flags:
        head += ("\n⚠ a QIR/CHANGE page exists and is NEWER than the FUNCS page "
                 "(added arguments, expanded caveats) — read the CHANGE version below first")
    if "new" in flags:
        head += "\n⚠ listed in QIR/NEW — API added in an incremental release"
    for label in ("changed", "new"):
        if label in flags:
            note = read_doc(DOC_DIRS[label], name)
            if note:
                head += f"\n\n--- QIR/{label.upper()} (newer) ---\n{note.strip()}"
    return f"{head}\n\n--- reference (older FUNCS page) ---\n{page.strip()}"


def tool_lib(args: dict) -> str:
    pattern = args["pattern"].strip().lower()
    usage = load_usage()
    helpers = usage.get("helpers", {})
    if not helpers:
        return ("usage_index.json missing or empty. Rebuild with:\n"
                "  python indexer.py --stats\n"
                "run from the ccbridge folder, after pointing CCBRIDGE_LIB_APD / "
                "CCBRIDGE_LIB_PCB at your own SKILL library folders (the Cadence "
                "examples are found automatically).")

    matches = sorted(n for n in helpers if pattern in n.lower())
    if not matches:
        return (f"no library helper matching {pattern!r} "
                f"({len(helpers)} indexed across {usage.get('files', 0)} .il files)")

    own = [n for n in matches if not helpers[n].get("official")]
    official = [n for n in matches if helpers[n].get("official")]
    ordered = own + official

    out = [f"{len(own)} library + {len(official)} official-example helper(s) "
           f"matching {pattern!r}", ""]
    for name in ordered[:20]:
        e = helpers[name]
        tag = " [Cadence example]" if e.get("official") else ""
        where = ", ".join(f"{d['lib']}/{d['file']}:{d['line']}" for d in e["defined"][:3])
        out.append(f"{name}{tag}  — defined {where}  · called {e['calls']}x")
        out += format_sites(e["sites"], 3)
    matches = ordered
    if len(matches) > 20:
        out.append(f"... and {len(matches) - 20} more")
    return "\n".join(out)


def _fmt_start(epoch) -> str:
    if epoch is None:
        return "start unknown"
    return "started " + time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(epoch))


def tool_status(_args: dict) -> str:
    iodir = allegro_eval.IO_DIR
    procs = bridge_io.running_allegro()
    lines = []
    if procs is None:
        lines.append("allegro.exe: could not list processes")
    elif not procs:
        lines.append("allegro.exe: NOT running")
    else:
        lines.append(f"allegro.exe: {len(procs)} running ("
                     + ", ".join(f"pid {p['pid']} {_fmt_start(p['start_epoch'])}"
                                 for p in procs) + ")")
        seen = []
        for p in procs:
            d = os.path.dirname(p["path"])
            if d and d not in seen:
                seen.append(d)
                release = os.path.basename(os.path.dirname(os.path.dirname(d)))
                lines.append(f"allegro.exe: running from {release} ({d})")
    try:
        lines.append(f"sendcmd: {find_sendcmd()} (best effort -- exits 0 even "
                     "when Allegro ignores the message)")
    except BridgeError as exc:
        lines.append(f"sendcmd: {exc}")
    if iodir:
        lines.append(f"IO directory: {iodir}")
        enabled = os.path.isfile(os.path.join(iodir, allegro_eval.ENABLE))
        marker = "present" if enabled else "absent"
        lines.append(f"enable marker: {marker} in the IO directory -- configuration, "
                     "not live state: it is read only when ccbridge.il loads, so a "
                     "marker created since then has armed nothing, auto-arming can "
                     "fail, and ccbridgeunwatch stops the timer without removing it. "
                     "The live answer is in the bridge line below")
    else:
        lines.append(f"IO directory: none -- {allegro_eval.NO_IO_DIR}")
    lines.extend(allegro_eval.owner_lines(iodir, procs))
    lines.append(allegro_eval.state_summary(iodir))
    note = allegro_eval.v1_stop_line(iodir)
    if note:
        lines.append(note)
    try:
        res = evaluate(STATUS_PROBE, iodir=iodir, timeout=15)
        lines.append(f"bridge: responding, result {res['result']} "
                     "(pong, drawing, poller, ccbridge.il version, graves)")
        for w in res.get("warnings", []):
            lines.append(f"bridge warning: {w}")
    except BridgeError as exc:
        lines.append(f"bridge: NOT responding -- {exc}")
    return "\n".join(lines)


HANDLERS = {
    "allegro_eval": tool_eval,
    "allegro_command": tool_command,
    "allegro_cookbook": tool_cookbook,
    "allegro_api": tool_api,
    "allegro_doc": tool_doc,
    "allegro_guide": tool_guide,
    "allegro_lib": tool_lib,
    "allegro_status": tool_status,
}


def dispatch(req: dict) -> dict | None:
    method = req.get("method")
    rid = req.get("id")

    if method == "initialize":
        protocol = (req.get("params") or {}).get("protocolVersion") or DEFAULT_PROTOCOL
        return ok(rid, {
            "protocolVersion": protocol,
            "capabilities": {"tools": {}},
            "serverInfo": SERVER_INFO,
        })

    if method == "tools/list":
        return ok(rid, {"tools": TOOLS})

    if method == "ping":
        return ok(rid, {})

    if method == "tools/call":
        params = req.get("params") or {}
        name = params.get("name")
        handler = HANDLERS.get(name)
        if handler is None:
            return ok(rid, content(f"unknown tool: {name}", error=True))
        try:
            return ok(rid, content(handler(params.get("arguments") or {})))
        except BridgeError as exc:
            return ok(rid, content(f"bridge error: {exc}", error=True))
        except (OSError, subprocess.SubprocessError, KeyError, ValueError) as exc:
            return ok(rid, content(f"{type(exc).__name__}: {exc}", error=True))

    if rid is None:
        return None
    return {"jsonrpc": "2.0", "id": rid,
            "error": {"code": -32601, "message": f"method not found: {method}"}}


def content(text: str, error: bool = False) -> dict:
    return {"content": [{"type": "text", "text": text}], "isError": error}


def ok(rid, result: dict) -> dict:
    return {"jsonrpc": "2.0", "id": rid, "result": result}


def _withdraw_on_exit() -> None:
    """Best-effort withdraw of a request still in flight at shutdown.

    evaluate() already withdraws in a finally that covers KeyboardInterrupt
    and SystemExit; this catches anything still registered when the
    interpreter exits. A hard kill (TerminateProcess) runs neither.
    """
    try:
        allegro_eval.abandon_inflight()
    except Exception:                                       # noqa: BLE001
        pass


def _exit_on_signal(signum, _frame):
    raise SystemExit(128 + signum)


def _install_shutdown_hooks() -> None:
    atexit.register(_withdraw_on_exit)
    for name in ("SIGTERM", "SIGBREAK"):
        sig = getattr(signal, name, None)
        if sig is not None:
            try:
                signal.signal(sig, _exit_on_signal)
            except (OSError, ValueError):
                pass


def main() -> int:
    _install_shutdown_hooks()
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except json.JSONDecodeError:
            continue
        resp = dispatch(req)
        if resp is not None:
            sys.stdout.write(json.dumps(resp) + "\n")
            sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
