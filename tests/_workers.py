"""Entry points for the multi-process tests. Each one installs the same
offline patches as SafeTestCase before doing anything, because a spawned
process starts from a fresh interpreter."""

from __future__ import annotations

import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
for _p in (ROOT, HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)


def _prepare(iodir: str) -> None:
    import _safety
    _safety.install_offline_patches(
        lambda: [{"pid": 4242, "path": r"C:\Fake\allegro.exe",
                  "start_epoch": int(time.time()) - 100}])
    _safety.assert_under_temp(iodir)


def eval_many(iodir: str, n: int, code: str = "count") -> list:
    """n evaluate() calls; returns [(seq, status, result or error text)]."""
    _prepare(iodir)
    import random
    import allegro_eval
    out = []
    for _ in range(n):
        try:
            res = allegro_eval.evaluate(code, iodir=iodir, send=False, timeout=20)
            out.append((res["seq"], res["status"], res["result"]))
        except allegro_eval.BridgeError as exc:
            out.append(("", "bridge-error", str(exc)))
        time.sleep(random.uniform(0, 0.02))
    return out


def hold_lock(iodir: str, flag: str, seconds: float) -> None:
    """Take client.lock, announce it through `flag`, then sit on it."""
    _prepare(iodir)
    import bridge_io
    with bridge_io.client_lock(iodir, 5):
        with open(flag, "w") as fh:
            fh.write(str(os.getpid()))
        time.sleep(seconds)
