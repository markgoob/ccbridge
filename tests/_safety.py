"""Base class for every offline ccbridge test.

Offline tests must never reach the live bridge: not the default IO directory
<USERPROFILE>/.ccbridge/<computer name>, not the former one in C:\\SPB_Data,
not allegro_sendcmd, not a running Allegro. SafeTestCase makes that
structural rather than a matter of care:

  * CCBRIDGE_TEST=1 is set, so bridge_io refuses any path under C:\\SPB_Data or
    the live <USERPROFILE>\\.ccbridge (and so does evaluate(), before it touches
    the disk). tempfile.gettempdir() is inside the profile too, but not under
    .ccbridge, so it stays allowed;
  * every IO directory comes from make_iodir(), which asserts it is under
    tempfile.gettempdir();
  * allegro_eval.find_sendcmd, allegro_eval.running_allegro_dirs and
    subprocess.run / Popen inside allegro_eval and bridge_io raise;
  * bridge_io.running_allegro returns a fixed fake (self.procs), because the
    timeout diagnosis asks for it on every timeout.
"""

from __future__ import annotations

import os
import shutil
import subprocess as _real_subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
for _p in (ROOT, HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

# Imported so the mock.patch targets below exist before any test runs.
import allegro_eval  # noqa: E402,F401
import bridge_io  # noqa: E402,F401


class NoSubprocess:
    """Stands in for the subprocess module: attributes pass through, launching raises."""

    def __getattr__(self, name):
        return getattr(_real_subprocess, name)

    def _refuse(self, *args, **kwargs):
        raise AssertionError("subprocess is disabled in offline ccbridge tests")

    run = Popen = call = check_call = check_output = _refuse


def refuse(*args, **kwargs):
    raise AssertionError("this call is disabled in offline ccbridge tests")


def assert_under_temp(path: str) -> None:
    root = os.path.normcase(os.path.realpath(tempfile.gettempdir()))
    real = os.path.normcase(os.path.realpath(path))
    if not (real == root or real.startswith(root.rstrip("\\/") + os.sep)):
        raise AssertionError(f"test IO directory {path} is not under {root}")


def install_offline_patches(procs_getter) -> list:
    """Start the patches; returns them so the caller can stop them."""
    patches = [
        mock.patch.dict(os.environ, {"CCBRIDGE_TEST": "1"}),
        mock.patch("allegro_eval.find_sendcmd", refuse),
        mock.patch("allegro_eval.running_allegro_dirs", refuse),
        mock.patch("allegro_eval.subprocess", NoSubprocess()),
        mock.patch("bridge_io.subprocess", NoSubprocess()),
        mock.patch("bridge_io.running_allegro", procs_getter),
    ]
    for p in patches:
        p.start()
    return patches


class SafeTestCase(unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.start_epoch = int(time.time()) - 100
        self.procs = [{"pid": 4242, "path": r"C:\Fake\tools\bin\allegro.exe",
                       "start_epoch": self.start_epoch}]
        for p in install_offline_patches(lambda: self.procs):
            self.addCleanup(p.stop)
        # evaluate()'s default iodir is the live one; make any accidental use
        # fail inside the guard rather than anywhere near the disk.
        self.assertEqual(os.environ.get("CCBRIDGE_TEST"), "1")

    def make_iodir(self) -> str:
        d = tempfile.mkdtemp(prefix="ccb_test_")
        assert_under_temp(d)
        self.addCleanup(shutil.rmtree, d, True)
        return d
