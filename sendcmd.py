"""Send a raw Allegro PCB Editor console command to the running session.

Thin wrapper over allegro_sendcmd.exe, which finds the Allegro window with
EnumWindows and delivers the command with SendMessageW. It reads the command
from stdin, so the command text is piped rather than passed as argv.

    python sendcmd.py 'skill load("~/pcbenv/ccbridge.il")'
"""

from __future__ import annotations

import subprocess
import sys

from allegro_eval import NO_WINDOW, BridgeError, find_sendcmd


def send(command: str, sendcmd: str | None = None, timeout: float = 30.0) -> str:
    """Deliver one console command; returns whatever allegro_sendcmd printed."""
    exe = find_sendcmd(sendcmd)
    proc = subprocess.run(
        [exe], input=f"{command}\n", capture_output=True, text=True,
        timeout=timeout, creationflags=NO_WINDOW,
    )
    out = (proc.stdout or "") + (proc.stderr or "")
    if "No Allegro found" in out:
        raise BridgeError("allegro_sendcmd could not find a running Allegro window")
    return out.strip()


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print(__doc__)
        return 2
    command = " ".join(argv[1:])
    try:
        out = send(command)
    except BridgeError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    print(f"sent    : {command}")
    print(f"sendcmd : {out!r}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
