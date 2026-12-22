"""Build the local indexes behind allegro_lib and allegro_api.

Usage index (usage_index.json): where each defun/procedure in your own Allegro
SKILL libraries and in the Cadence SKILL examples is defined and called. The
library folders come from CCBRIDGE_LIB_APD and CCBRIDGE_LIB_PCB. Strictly
read-only over the source roots: it opens files in binary, decodes a copy, and
writes only to its own output JSON. Never point the output at a library root.

API index (api_index.json): the axl* function names bound in the running
Allegro session, asked through the bridge with listFunctions("^axl"). Build it
once per Allegro release, with Allegro open and the bridge responding.

    python indexer.py                 # rebuild usage_index.json
    python indexer.py --stats         # rebuild and print a summary
    python indexer.py --api-index     # build api_index.json from the live session
    python indexer.py --api-index --iodir <dir>   # bridge IO directory, if not the default

Both files are generated on your machine and are not tracked.

Why not just grep: SKILL comments (`;` to end of line, `/* */` blocks) and
string literals produce a lot of false call sites. This strips both with a
small state walker before matching, so "used 12 times" means 12 real calls.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from collections import defaultdict

import cadence

HERE = os.path.dirname(os.path.abspath(__file__))
OUTPUT = os.path.join(HERE, "usage_index.json")
API_OUTPUT = os.path.join(HERE, "api_index.json")

# The library roots are your own APD and PCB SKILL library folders. Their
# location differs per machine, so it comes from the environment instead of
# being pinned here; an unset variable skips that root and main() says so.
LIB_ENV = {"APD": "CCBRIDGE_LIB_APD", "PCB": "CCBRIDGE_LIB_PCB"}

# label -> (directory, recurse). Labels surface in tool output, so keep them short.
# Library roots are scanned flat on purpose: a .old/ subdirectory holding
# superseded copies would otherwise show up as duplicate definitions.
# EX is discovered rather than pinned: a wrong path here shows up as "indexed 0
# files", not as an error naming the directory it failed to read.
ROOTS = {
    "APD": (os.environ.get(LIB_ENV["APD"], ""), False),
    "PCB": (os.environ.get(LIB_ENV["PCB"], ""), False),
    "EX": (cadence.find(cadence.EXAMPLES), True),
}

# Official Cadence examples are reference material, not our helpers.
EXAMPLE_LABELS = {"EX"}
SKIP_DIRS = {".old", "DOC", "FUNCS", "CHANGE", "NEW"}

ENCODINGS = ("utf-8", "cp950", "latin-1")
MAX_SITES = 6
MAX_TEXT = 160

DEF_RE = re.compile(r"\b(?:defun|procedure)\s*\(\s*([A-Za-z_][A-Za-z0-9_]*)")
AXL_RE = re.compile(r"\b(axl[A-Za-z][A-Za-z0-9_]*)\s*\(")
NAME_RE = re.compile(r"\b([A-Za-z_][A-Za-z0-9_]*)\s*\(")
# axlCmdRegister("cmd" 'myFunc) and callbacks pass functions as quoted symbols,
# so a name can be live without ever appearing as name(. Count those too, or the
# "never called" figure is badly inflated.
QUOTE_RE = re.compile(r"'([A-Za-z_][A-Za-z0-9_]*)")


def decode(raw: bytes) -> str:
    for enc in ENCODINGS:
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("latin-1", errors="replace")


def strip_noise(text: str) -> str:
    """Blank out string literals and comments, preserving line structure.

    Replacing rather than deleting keeps line numbers aligned with the source.
    """
    out = []
    i, n = 0, len(text)
    while i < n:
        ch = text[i]
        if ch == '"':
            out.append(" ")
            i += 1
            while i < n:
                if text[i] == "\\" and i + 1 < n:
                    out.append(" " if text[i + 1] != "\n" else "\n")
                    out.append(" ")
                    i += 2
                    continue
                if text[i] == '"':
                    i += 1
                    break
                out.append("\n" if text[i] == "\n" else " ")
                i += 1
            out.append(" ")
            continue
        if ch == ";":
            while i < n and text[i] != "\n":
                out.append(" ")
                i += 1
            continue
        if ch == "/" and i + 1 < n and text[i + 1] == "*":
            i += 2
            out.append("  ")
            while i < n and not (text[i] == "*" and i + 1 < n and text[i + 1] == "/"):
                out.append("\n" if text[i] == "\n" else " ")
                i += 1
            i = min(i + 2, n)
            out.append("  ")
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def iter_files():
    for label, (root, recurse) in ROOTS.items():
        if not os.path.isdir(root):
            continue
        if not recurse:
            for name in sorted(os.listdir(root)):
                if name.lower().endswith(".il"):
                    yield label, os.path.join(root, name), name
            continue
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
            for name in sorted(filenames):
                if name.lower().endswith(".il"):
                    rel = os.path.relpath(os.path.join(dirpath, name), root)
                    yield label, os.path.join(dirpath, name), rel.replace("\\", "/")


def build() -> dict:
    files = []
    defs: dict[str, list] = defaultdict(list)
    api: dict[str, dict] = {}
    raw_calls: dict[str, int] = defaultdict(int)
    call_sites: dict[str, list] = defaultdict(list)

    for label, path, name in iter_files():
        try:
            text = decode(open(path, "rb").read())
        except OSError:
            continue
        clean = strip_noise(text)
        src_lines = text.splitlines()
        files.append({"lib": label, "file": name})

        for m in DEF_RE.finditer(clean):
            line = clean.count("\n", 0, m.start()) + 1
            defs[m.group(1)].append({"lib": label, "file": name, "line": line})

        for m in AXL_RE.finditer(clean):
            fn = m.group(1)
            line = clean.count("\n", 0, m.start()) + 1
            entry = api.setdefault(fn, {"count": 0, "libs": [], "sites": []})
            entry["count"] += 1
            if label not in entry["libs"]:
                entry["libs"].append(label)
            if len(entry["sites"]) < MAX_SITES:
                text_line = src_lines[line - 1].strip() if line <= len(src_lines) else ""
                entry["sites"].append({
                    "lib": label, "file": name, "line": line,
                    "text": text_line[:MAX_TEXT],
                })

        for regex, kind in ((NAME_RE, "call"), (QUOTE_RE, "ref")):
            for m in regex.finditer(clean):
                fn = m.group(1)
                raw_calls[fn] += 1
                line = clean.count("\n", 0, m.start()) + 1
                if len(call_sites[fn]) < MAX_SITES:
                    text_line = src_lines[line - 1].strip() if line <= len(src_lines) else ""
                    call_sites[fn].append({
                        "lib": label, "file": name, "line": line,
                        "kind": kind, "text": text_line[:MAX_TEXT],
                    })

    # Keep call counts only for names the libraries actually define.
    helpers = {}
    for name, sites in defs.items():
        helpers[name] = {
            "official": all(s["lib"] in EXAMPLE_LABELS for s in sites),
            "defined": sites,
            "calls": max(0, raw_calls.get(name, 0) - len(sites)),
            "sites": [s for s in call_sites.get(name, [])
                      if not any(d["file"] == s["file"] and d["line"] == s["line"]
                                 for d in sites)][:MAX_SITES],
        }

    return {
        "roots": ROOTS,
        "files": len(files),
        "apiSymbols": len(api),
        "helperSymbols": len(helpers),
        "api": api,
        "helpers": helpers,
    }


# ------------------------------------------------------------ API index

# One request: print every axl* name on its own line into the output capture
# and return (count release). A name list of a thousand-odd entries is tens of
# kilobytes, far below what allegro_eval reads back, and one name per line
# keeps the parse independent of how %L would wrap or quote one long list.
# The count lets the client prove the capture is complete. axlVersion sits in
# an errset because only the count is essential; the release is a label.
API_CODE = (
    "let( (n rel)\n"
    "    n = 0\n"
    '    foreach( s listFunctions("^axl")\n'
    '        printf("%L\\n" s)\n'
    "        n = n + 1\n"
    "    )\n"
    "    rel = car(errset(axlVersion('fullVersion) nil))\n"
    "    list(n if(stringp(rel) rel nil))\n"
    ")"
)
API_TIMEOUT = 120.0
# %L prints a symbol bare and a string quoted; accept both.
API_NAME_RE = re.compile(r'^"?(axl[A-Za-z0-9_]+)"?$')
API_RESULT_RE = re.compile(r'^\(\s*(\d+)\s+(?:"((?:[^"\\]|\\.)*)"|nil)\s*\)$')


class ApiIndexError(Exception):
    pass


def build_api_index(iodir: str, timeout: float = API_TIMEOUT) -> dict:
    """Ask the live session for its axl* names; returns the api_index.json data.

    Raises ApiIndexError (or allegro_eval.BridgeError) without writing anything.
    """
    import allegro_eval   # only this mode talks to Allegro

    res = allegro_eval.evaluate(API_CODE, iodir=iodir, timeout=timeout)
    if res.get("status") != "ok":
        raise ApiIndexError(f"the request failed in Allegro (status {res.get('status')}):\n"
                            + (res.get("output") or "").strip()[:2000])
    m = API_RESULT_RE.match((res.get("result") or "").strip())
    if not m:
        raise ApiIndexError(f"unexpected result {res.get('result', '')[:200]!r}")
    count = int(m.group(1))
    release = m.group(2) or "unknown"
    names = []
    for line in (res.get("output") or "").splitlines():
        hit = API_NAME_RE.match(line.strip())
        if hit:
            names.append(hit.group(1))
    if count == 0:
        raise ApiIndexError('listFunctions("^axl") returned no names; is this an '
                            "Allegro PCB Editor / APD session?")
    if len(names) != count:
        hint = " ".join(res.get("warnings") or [])
        raise ApiIndexError(f"the session reported {count} names but the output capture "
                            f"held {len(names)}; nothing was written. {hint}".rstrip())
    return {
        "release": release,
        "source": 'listFunctions("^axl") in the running session, via ccbridge',
        "extracted": time.strftime("%Y-%m-%d"),
        "count": len(set(names)),
        "symbols": sorted(set(names)),
    }


def write_json(path: str, data: dict) -> None:
    """Write through a temporary file, so a failed run leaves the old file intact."""
    tmp = f"{path}.{os.getpid()}.tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


_EXT_PREFIX = "\\\\?\\"
_EXT_UNC_PREFIX = "\\\\?\\UNC\\"


def _strip_extended(p: str) -> str:
    r"""Drop Windows extended-length prefixes (\\?\ and \\?\UNC\) before comparing."""
    if p[:len(_EXT_UNC_PREFIX)].upper() == _EXT_UNC_PREFIX.upper():
        return "\\\\" + p[len(_EXT_UNC_PREFIX):]
    if p.startswith(_EXT_PREFIX):
        return p[len(_EXT_PREFIX):]
    return p


def _inside(path: str, root: str) -> bool:
    r"""True when path is root itself or lies under it.

    Both sides go through realpath (resolving junctions and symlinks; a file
    that does not exist yet is resolved non-strictly), then lose any
    extended-length prefix, then normcase, so case, \\?\ spellings and
    links cannot slip an output path past the check. A sibling that only
    shares a name prefix (lib2 next to lib) is not inside.
    """
    p = os.path.normcase(_strip_extended(os.path.realpath(path)))
    r = os.path.normcase(_strip_extended(os.path.realpath(root)))
    try:
        return os.path.commonpath([p, r]) == r
    except ValueError:
        # Different drives or shares cannot nest; anything else is unexpected.
        if os.path.splitdrive(p)[0] != os.path.splitdrive(r)[0]:
            return False
        raise


def api_main(args) -> int:
    import allegro_eval

    iodir = args.iodir or allegro_eval.IO_DIR
    out = args.out or API_OUTPUT
    try:
        data = build_api_index(iodir, args.timeout)
    except (ApiIndexError, allegro_eval.BridgeError) as exc:
        print(f"api index not built: {exc}", file=sys.stderr)
        print("Allegro must be running with ccbridge.il loaded; check with "
              "'python allegro_eval.py --ping' (add --iodir if you use one).",
              file=sys.stderr)
        return 1
    write_json(out, data)
    print(f"api index: {data['count']} axl* names from {data['release']} -> {out}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--stats", action="store_true",
                    help="usage index: print the most-used axl* APIs")
    ap.add_argument("--api-index", action="store_true",
                    help="build api_index.json from the running Allegro session instead")
    ap.add_argument("--iodir", default=None,
                    help="with --api-index: bridge IO directory (default: allegro_eval.IO_DIR)")
    ap.add_argument("--timeout", type=float, default=API_TIMEOUT,
                    help="with --api-index: seconds to wait for Allegro")
    ap.add_argument("--out", default=None,
                    help="output file (default: usage_index.json, or api_index.json "
                         "with --api-index, next to this script)")
    args = ap.parse_args(argv)

    if args.iodir and not args.api_index:
        ap.error("--iodir only applies to --api-index")
    out = args.out or (API_OUTPUT if args.api_index else OUTPUT)

    # Both modes write a file, so both are checked before anything runs.
    for label, (root, _rec) in ROOTS.items():
        # realpath("") is the CWD, so an undiscovered root would otherwise
        # match every output path under it.
        if not root:
            if label in LIB_ENV and not args.api_index:
                print(f"note: {LIB_ENV[label]} is not set; skipping the {label} library",
                      file=sys.stderr)
            continue
        if _inside(out, root):
            msg = f"refusing to write inside library root {label} ({root})"
            if not args.out:
                msg += (" (the default output sits next to indexer.py; "
                        "pass --out with a path outside the library)")
            ap.error(msg)

    if args.api_index:
        return api_main(args)

    data = build()
    write_json(out, data)

    print(f"indexed {data['files']} .il files -> {out}")
    print(f"  axl* APIs used : {data['apiSymbols']}")
    print(f"  library defuns : {data['helperSymbols']}")

    if args.stats:
        top = sorted(data["api"].items(), key=lambda kv: -kv[1]["count"])[:25]
        print("\nmost-used axl* APIs:")
        for name, e in top:
            print(f"  {name:<32} {e['count']:>5}  {'/'.join(e['libs'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
