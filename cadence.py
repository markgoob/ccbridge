"""One place that knows where the Cadence install is.

The install directory is named by the installer, not by the release: SPB 17.4
lands in C:\\Cadence\\Cadence_SPB_17.4-2019 and 17.2 in
C:\\Cadence\\Cadence_SPB_17.2-2016. Neither matches a pinned "SPB_23.1" nor an
"SPB_*" glob, and the failure is silent rather than loud -- allegro_doc answers
"no page", indexer reports 0 files, and nothing says the path was wrong.
allegro_eval, indexer, mcp_server and cookbook each used to carry their own
copy of this glob; they all ask here now.

Nothing here raises and nothing here is release-specific. A missing install
yields "" and the caller decides what that means -- note that
os.path.join("", tail) is a RELATIVE path that resolves against the CWD, so ""
must never be joined blindly.
"""

from __future__ import annotations

import glob
import os

BASE = r"C:\Cadence"

# Relative to an install root. Callers name these rather than spelling paths,
# so a layout change lands here and not in five modules.
SENDCMD = os.path.join("tools", "bin", "allegro_sendcmd.exe")
EXAMPLES = os.path.join("share", "pcb", "examples", "skill")
DOC = os.path.join(EXAMPLES, "DOC")
FUNCS = os.path.join(DOC, "FUNCS")
BATCHHELP = os.path.join("share", "pcb", "batchhelp")


def roots(tail: str = "") -> list[str]:
    """Install roots that actually contain `tail`, preferred first.

    CDSROOT is Cadence's own "this is the install" variable, so it wins when it
    is set and holds what was asked for. That is the only escape hatch for a
    site installed outside BASE, and it applies to every lookup -- it used to
    steer allegro_sendcmd.exe alone, which left allegro_doc pinned to a tree
    the rest of the bridge was not using.

    Remaining roots sort by name in reverse, putting the later-named release
    first. An upgrade leaves the previous tree as <name>_old; those are dropped
    so a superseded install cannot win that sort. Requiring `tail` to exist is
    what keeps a half-removed tree from answering.
    """
    found = sorted((d for d in glob.glob(os.path.join(BASE, "*"))
                    if os.path.isdir(d) and not d.endswith("_old")
                    and os.path.exists(os.path.join(d, tail))), reverse=True)

    cdsroot = os.environ.get("CDSROOT")
    if cdsroot and os.path.exists(os.path.join(cdsroot, tail)):
        found = [cdsroot] + [d for d in found
                             if os.path.normcase(d) != os.path.normcase(cdsroot)]
    return found


def root(tail: str = "") -> str:
    """The preferred install root holding `tail`, or "" if none does."""
    hits = roots(tail)
    return hits[0] if hits else ""


def find(tail: str) -> str:
    """`tail` under the preferred install root, or "" if no install has it.

    Resolve a tree once and join deeper paths onto that result. Calling find()
    separately for FUNCS and for QIR/NEW could answer from two different
    installs on a machine with more than one.
    """
    base = root(tail)
    return os.path.join(base, tail) if base else ""


def release(tail: str = "") -> str:
    """Name of the install directory answering for `tail`; "" if none does.

    The directory name is the only release label available -- the tree carries
    no version file -- so tool output should cite this rather than a hard-coded
    release that goes stale on the next machine.
    """
    return os.path.basename(root(tail).rstrip(os.sep))


def count(tail: str) -> int:
    """How many entries the installed directory `tail` holds; 0 if absent.

    Page counts are release-specific: DOC/FUNCS ships 833 pages on 17.4 and
    858 on 23.1, so anything quoting a count should measure the tree it is
    actually reading. DOC/QIR/CHANGE (47) and NEW (46) happen to match across
    both, but that is not a guarantee worth writing down.
    """
    directory = find(tail)
    return len(os.listdir(directory)) if directory and os.path.isdir(directory) else 0
