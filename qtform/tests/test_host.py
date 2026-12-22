"""Offline tests for qtform_host.py (no Allegro needed).

  python -m unittest discover -s qtform/tests -v      (from the repo root)

The subprocess tests start the host the way cdsServIpc is suspected to:
pipes on stdin/stdout and STARTF_USESHOWWINDOW + SW_HIDE.
"""

import ctypes
import ctypes.wintypes as wt
import os
import subprocess
import sys
import threading
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
UI = os.path.join(ROOT, "demo", "net_browser.ui")
sys.path.insert(0, ROOT)

import qtform_host as qh  # noqa: E402


class SexpTests(unittest.TestCase):
    def test_round_trip(self):
        value = ["event", "filter", "textChanged", 'a "q" \\ b\n\tc', True, None, ["x", "y"]]
        self.assertEqual(qh.parse_sexp(qh.to_skill(value)),
                         ["event", "filter", "textChanged", 'a "q" \\ b\n\tc', True, None, ["x", "y"]])

    def test_reads_skill_print_output(self):
        # shapes SKILL's %L produces
        self.assertEqual(qh.parse_sexp('("set" "count" "12 nets")'), ["set", "count", "12 nets"])
        self.assertEqual(qh.parse_sexp('("items" "nets" ("GND" "VCC"))'), ["items", "nets", ["GND", "VCC"]])
        self.assertEqual(qh.parse_sexp('("items" "nets" nil)'), ["items", "nets", None])
        self.assertEqual(qh.parse_sexp('("set" "spin" -5)'), ["set", "spin", -5])
        self.assertEqual(qh.parse_sexp('("x" "\\101\\102")'), ["x", "AB"])
        self.assertEqual(qh.parse_sexp("(raise)"), ["raise"])

    def test_numbers_never_leave_as_bare_atoms(self):
        self.assertEqual(qh.to_skill(["event", "spin", "valueChanged", "-5"]),
                         '("event" "spin" "valueChanged" "-5")')

    def test_rejects_garbage(self):
        for bad in ('("a"', '"abc', ")", '("a") ("b")'):
            with self.assertRaises(ValueError):
                qh.parse_sexp(bad)


class InProcessTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from PySide6.QtCore import QFile, QIODevice
        from PySide6.QtUiTools import QUiLoader
        f = QFile(UI)
        self.assertTrue(f.open(QIODevice.OpenModeFlag.ReadOnly))
        self.root = QUiLoader().load(f)
        f.close()
        self.host = qh.FormHost(self.root, "utf-8", debounce_ms=0)
        self.sent = []
        self.host.send = lambda *m: self.sent.append(list(m))

    def tearDown(self):
        self.root.deleteLater()

    def test_fields_found(self):
        for name in ("filter", "nets", "count", "autoHighlight", "clearHighlight", "close", "status"):
            self.assertIn(name, self.host.fields)

    def test_user_edits_emit_events(self):
        self.root.findChild(object, "filter").setText("GND*")
        self.root.findChild(object, "autoHighlight").setChecked(False)
        self.root.findChild(object, "clearHighlight").click()
        self.assertEqual(self.sent, [
            ["event", "filter", "textChanged", "GND*"],
            ["event", "autoHighlight", "toggled", False],
            ["event", "clearHighlight", "clicked", None],
        ])

    def test_skill_commands_apply_without_echo(self):
        self.host.on_line('("items" "nets" ("GND" "VCC" "N001"))\n')
        self.host.on_line('("set" "filter" "V*")\n')
        self.host.on_line('("set" "nets" ("VCC" "N001"))\n')
        self.host.on_line('("enable" "refresh" nil)\n')
        self.host.on_line('("set" "count" "3 nets")\n')
        nets = self.host.fields["nets"]
        self.assertEqual([nets.item(i).text() for i in range(nets.count())], ["GND", "VCC", "N001"])
        self.assertEqual(sorted(i.text() for i in nets.selectedItems()), ["N001", "VCC"])
        self.assertEqual(self.host.fields["filter"].text(), "V*")
        self.assertFalse(self.host.fields["refresh"].isEnabled())
        self.assertEqual(self.host.fields["count"].text(), "3 nets")
        self.assertEqual(self.sent, [], "SKILL-driven changes must not echo back as events")

    def test_bad_commands_report_errors(self):
        self.host.on_line('("set" "nope" "x")\n')
        self.host.on_line('("frobnicate")\n')
        self.host.on_line('("set" "filter"\n')
        self.assertEqual([m[0] for m in self.sent], ["error", "error", "error"])

    def test_debounce_coalesces_typing(self):
        from PySide6.QtCore import QEventLoop, QTimer
        self.host.debounce_ms = 30
        edit = self.host.fields["filter"]
        for text in ("G", "GN", "GND"):
            edit.setText(text)
        loop = QEventLoop()
        QTimer.singleShot(120, loop.quit)
        loop.exec()
        self.assertEqual(self.sent, [["event", "filter", "textChanged", "GND"]])

    def test_skill_set_cancels_pending_debounce(self):
        from PySide6.QtCore import QEventLoop, QTimer
        self.host.debounce_ms = 40
        edit = self.host.fields["filter"]
        edit.setText("old")                       # user edit, still in the debounce window
        self.host.on_line('("set" "filter" "new")\n')
        loop = QEventLoop()
        QTimer.singleShot(150, loop.quit)
        loop.exec()
        self.assertEqual(edit.text(), "new")
        self.assertEqual(self.sent, [], "a stale user value must not follow a SKILL set")

    def test_set_list_nil_clears_blank_items_too(self):
        self.host.on_line('("items" "nets" ("" "VCC"))\n')
        nets = self.host.fields["nets"]
        nets.item(0).setSelected(True)
        self.sent.clear()
        self.host.on_line('("set" "nets" nil)\n')
        self.assertEqual(nets.selectedItems(), [])
        self.assertEqual(self.sent, [])


class SideEffectEchoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def test_exclusive_radio_sibling_does_not_echo(self):
        from PySide6.QtWidgets import QRadioButton, QVBoxLayout, QWidget
        root = QWidget()
        layout = QVBoxLayout(root)
        a, b = QRadioButton("a"), QRadioButton("b")
        a.setObjectName("a")
        b.setObjectName("b")
        layout.addWidget(a)
        layout.addWidget(b)
        a.setChecked(True)
        host = qh.FormHost(root, "utf-8", debounce_ms=0)
        sent = []
        host.send = lambda *m: sent.append(list(m))
        host.on_line('("set" "b" t)\n')
        self.assertTrue(b.isChecked())
        self.assertFalse(a.isChecked())
        self.assertEqual(sent, [], "unchecking the sibling is a side effect of SKILL's set")
        a.click()                                  # a real user click still reports both
        self.assertIn(["event", "a", "toggled", True], sent)
        root.deleteLater()


@unittest.skipUnless(sys.platform == "win32", "Windows SW_HIDE behaviour")
class SubprocessTests(unittest.TestCase):
    def tearDown(self):
        for stream in ("stdin", "stdout", "stderr"):
            f = getattr(getattr(self, "proc", None), stream, None)
            if f and not f.closed:
                f.close()

    def start(self):
        si = subprocess.STARTUPINFO()
        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        si.wShowWindow = 0  # SW_HIDE, as a service-style launcher would
        self.proc = subprocess.Popen(
            [sys.executable, "-u", os.path.join(ROOT, "qtform_host.py"), UI, "--debounce-ms", "0"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            startupinfo=si)
        return self.proc

    def readline(self, p, timeout=20):
        """readline() with a deadline; a silent host fails the test instead of hanging it."""
        box = []
        t = threading.Thread(target=lambda: box.append(p.stdout.readline()), daemon=True)
        t.start()
        t.join(timeout)
        if not box:
            p.kill()
            p.wait(10)
            self.fail(f"host wrote no line within {timeout} s")
        return box[0]

    @staticmethod
    def visible_windows(pid):
        user32 = ctypes.windll.user32
        found = []
        proto = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)

        def cb(hwnd, _):
            owner = wt.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
            if owner.value == pid and user32.IsWindowVisible(hwnd):
                buf = ctypes.create_unicode_buffer(256)
                user32.GetWindowTextW(hwnd, buf, 256)
                found.append((buf.value, hwnd))
            return True

        user32.EnumWindows(proto(cb), 0)
        return found

    def titles(self, pid):
        return [title for title, _ in self.visible_windows(pid)]

    def test_hidden_start_still_shows_and_talks(self):
        p = self.start()
        try:
            ready = qh.parse_sexp(self.readline(p).decode())
            self.assertEqual(ready[0], "ready")
            self.assertEqual(int(ready[1]), p.pid)
            time.sleep(0.5)
            self.assertIn("Net Browser (Qt)", self.titles(p.pid))

            p.stdin.write(b'("title" "renamed")\n("set" "missing" "x")\n')
            p.stdin.flush()
            err = qh.parse_sexp(self.readline(p).decode())
            self.assertEqual(err[0], "error")
            self.assertIn("missing", err[1])
            time.sleep(0.3)
            self.assertIn("renamed", self.titles(p.pid))

            p.stdin.write(b'("close")\n')
            p.stdin.flush()
            self.assertEqual(p.wait(timeout=10), 0)
            self.assertEqual(p.stdout.read(), b"", "close from SKILL must not send (closed)")
        finally:
            if p.poll() is None:
                p.kill()

    def test_stdin_eof_ends_host(self):
        p = self.start()
        try:
            self.readline(p)
            p.stdin.close()
            self.assertEqual(p.wait(timeout=10), 0)
        finally:
            if p.poll() is None:
                p.kill()

    def test_user_close_sends_closed_then_exits(self):
        p = self.start()
        try:
            self.readline(p)
            time.sleep(0.5)
            windows = [h for title, h in self.visible_windows(p.pid) if title == "Net Browser (Qt)"]
            self.assertTrue(windows)
            WM_CLOSE = 0x0010
            ctypes.windll.user32.PostMessageW(windows[0], WM_CLOSE, 0, 0)
            self.assertEqual(qh.parse_sexp(self.readline(p).decode()), ["closed"])
            self.assertEqual(p.wait(timeout=10), 0)
        finally:
            if p.poll() is None:
                p.kill()

    def test_close_and_eof_handled_while_nobody_reads_stdout(self):
        # Allegro busy: nothing drains the pipe. Each bad command makes the
        # host write an error line, far more than the pipe buffer holds.
        p = self.start()
        try:
            self.readline(p)
            bad = b'("set" "' + b"x" * 150 + b'" "y")\n'
            p.stdin.write(bad * 400 + b'("close")\n')
            p.stdin.flush()
            p.stdin.close()
            self.assertEqual(p.wait(timeout=15), 0, "host must exit without its stdout being read")
        finally:
            if p.poll() is None:
                p.kill()


if __name__ == "__main__":
    unittest.main()
