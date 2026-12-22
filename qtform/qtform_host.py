"""Qt Designer form host for Allegro SKILL.

Allegro starts this script with ipcBeginProcess(). It loads a .ui file made
in Qt Designer, shows it, and talks to SKILL over stdin/stdout, one
S-expression per line:

  host -> SKILL   ("ready" "<pid>")
                  ("event" "<field>" "<signal>" <value>)
                  ("closed")
                  ("error" "<message>")
  SKILL -> host   ("set" "<field>" <value>)
                  ("items" "<field>" ("a" "b" ...))
                  ("enable" "<field>" t|nil)
                  ("visible" "<field>" t|nil)
                  ("title" "<text>")
                  ("raise")
                  ("close")

Values sent to SKILL are only strings, t, nil and lists of those. Numbers go
out as strings: the SKILL reader treats `"x" -5` as infix subtraction, so a
bare negative number would be silently mangled.
"""

import argparse
import ctypes
import os
import queue
import sys
import threading
import time

from PySide6.QtCore import QFile, QIODevice, QObject, Qt, QTimer, Signal
from PySide6.QtUiTools import QUiLoader
from PySide6.QtWidgets import (
    QAbstractButton, QApplication, QCheckBox, QComboBox, QDialog,
    QDoubleSpinBox, QLabel, QLineEdit, QListWidget, QPlainTextEdit,
    QProgressBar, QRadioButton, QSlider, QSpinBox, QTextEdit, QWidget,
)

# ---------------------------------------------------------------- S-expressions

_SKILL_ESCAPES = {"\\": "\\\\", '"': '\\"', "\n": "\\n", "\t": "\\t", "\r": "\\r"}
_READ_ESCAPES = {"n": "\n", "t": "\t", "r": "\r", "b": "\b", "f": "\f",
                 "e": "\x1b", "\\": "\\", '"': '"'}


def to_skill(value):
    """Serialise a Python value as SKILL-readable text."""
    if value is True:
        return "t"
    if value is None or value is False:
        return "nil"
    if isinstance(value, (list, tuple)):
        return "(" + " ".join(to_skill(v) for v in value) + ")"
    text = str(value)
    return '"' + "".join(_SKILL_ESCAPES.get(c, c) for c in text) + '"'


def parse_sexp(text):
    """Parse one S-expression as printed by SKILL's %L.

    Strings become str, t becomes True, nil becomes None, numbers stay
    numbers, other symbols become str.
    """
    pos = 0
    n = len(text)

    def skip_ws():
        nonlocal pos
        while pos < n and text[pos].isspace():
            pos += 1

    def read():
        nonlocal pos
        skip_ws()
        if pos >= n:
            raise ValueError("unexpected end of input")
        c = text[pos]
        if c == "(":
            pos += 1
            items = []
            while True:
                skip_ws()
                if pos >= n:
                    raise ValueError("missing )")
                if text[pos] == ")":
                    pos += 1
                    return items
                items.append(read())
        if c == ")":
            raise ValueError("unexpected )")
        if c == '"':
            pos += 1
            out = []
            while True:
                if pos >= n:
                    raise ValueError("unterminated string")
                c = text[pos]
                if c == '"':
                    pos += 1
                    return "".join(out)
                if c == "\\" and pos + 1 < n:
                    nxt = text[pos + 1]
                    if nxt in "01234567":
                        end = pos + 1
                        while end < n and end < pos + 4 and text[end] in "01234567":
                            end += 1
                        out.append(chr(int(text[pos + 1:end], 8)))
                        pos = end
                        continue
                    out.append(_READ_ESCAPES.get(nxt, nxt))
                    pos += 2
                    continue
                out.append(c)
                pos += 1
        start = pos
        while pos < n and not text[pos].isspace() and text[pos] not in '()"':
            pos += 1
        atom = text[start:pos]
        if atom == "t":
            return True
        if atom == "nil":
            return None
        try:
            return int(atom)
        except ValueError:
            pass
        try:
            return float(atom)
        except ValueError:
            return atom

    value = read()
    skip_ws()
    if pos != n:
        raise ValueError("trailing data after expression")
    return value


# ---------------------------------------------------------------- Win32 helpers

def force_visible(widget):
    """Show a top-level window even when started with SW_HIDE.

    Inferred, not observed: cdsServIpc probably starts the child with
    STARTF_USESHOWWINDOW/SW_HIDE (its STARTUPINFO was never inspected).
    Windows then ignores the first ShowWindow() on an overlapped window,
    which would explain why a plain Qt window launched from ipcBeginProcess
    never appears, and why a frameless window (not overlapped) does. What was
    measured: a Qt window started with SW_HIDE stays invisible without this
    call and shows with it (tests/test_host.py), and on Allegro 17.4 the form
    appears with it.
    """
    if sys.platform != "win32":
        return
    user32 = ctypes.windll.user32
    hwnd = int(widget.winId())
    SW_SHOWNORMAL = 1
    user32.ShowWindow(hwnd, SW_SHOWNORMAL)
    user32.SetForegroundWindow(hwnd)


# ---------------------------------------------------------------- host

class StdinReader(QObject):
    line = Signal(str)
    eof = Signal()

    def __init__(self, encoding):
        super().__init__()
        self._encoding = encoding

    def start(self):
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        for raw in sys.stdin.buffer:
            self.line.emit(raw.decode(self._encoding, errors="replace"))
        self.eof.emit()


class StdoutWriter(QObject):
    """Writes lines to the pipe on its own thread.

    Allegro can stop reading the pipe for a while (a long SKILL command, a
    modal dialog). Writing on the GUI thread would then block once the pipe
    buffer fills: the form freezes, and a queued ("close") or stdin EOF is
    never processed, so the host cannot even exit.
    """
    broken = Signal()

    def __init__(self, stream):
        super().__init__()
        self._stream = stream
        self._queue = queue.Queue()
        self._dead = False
        threading.Thread(target=self._run, daemon=True).start()

    def put(self, data):
        if not self._dead:
            self._queue.put(data)

    def _run(self):
        while True:
            data = self._queue.get()
            try:
                if not self._dead:
                    self._stream.write(data)
                    self._stream.flush()
            except (OSError, ValueError):
                self._dead = True
                self.broken.emit()
            finally:
                self._queue.task_done()

    def drain(self, timeout):
        """Waits up to timeout seconds for queued lines to reach the pipe."""
        deadline = time.monotonic() + timeout
        while self._queue.unfinished_tasks and time.monotonic() < deadline:
            time.sleep(0.01)


class FormHost(QObject):
    def __init__(self, root, encoding, debounce_ms, log_path=None, writer=None):
        super().__init__()
        self.root = root
        self.encoding = encoding
        self.debounce_ms = debounce_ms
        self._log = open(log_path, "a", encoding="utf-8", buffering=1) if log_path else None
        self._writer = writer
        self.fields = {}
        self._pending = {}
        self._applying = 0
        self._closing_from_skill = False
        self._closed = False
        self._collect_fields()
        self._connect_signals()

    # -- output

    def log(self, direction, text):
        if self._log:
            self._log.write(f"{time.strftime('%H:%M:%S')}.{int(time.time() * 1000) % 1000:03d} "
                            f"{direction} {text[:300]}\n")

    def send(self, *message):
        text = to_skill(list(message))
        self.log("->", text)
        data = (text + "\n").encode(self.encoding, errors="replace")
        if self._writer is None:
            self._writer = StdoutWriter(sys.stdout.buffer)
        self._writer.put(data)

    def _event(self, name, signal, value):
        # A SKILL command can change other widgets as a side effect (checking
        # one exclusive radio button unchecks its sibling); none of that is
        # the user's doing, so nothing is reported while a command applies.
        if self._applying:
            return
        self.send("event", name, signal, value)

    # -- field discovery

    def _collect_fields(self):
        for w in [self.root] + self.root.findChildren(QWidget):
            name = w.objectName()
            if name and not name.startswith("qt_") and name not in self.fields:
                self.fields[name] = w

    def _connect_signals(self):
        for name, w in self.fields.items():
            if w is self.root:
                continue
            if isinstance(w, QLineEdit):
                w.textChanged.connect(lambda text, n=name: self._debounced(n, "textChanged", text))
                w.returnPressed.connect(lambda n=name, w=w: self._event(n, "returnPressed", w.text()))
            elif isinstance(w, (QCheckBox, QRadioButton)):
                w.toggled.connect(lambda on, n=name: self._event(n, "toggled", bool(on)))
            elif isinstance(w, QAbstractButton):
                if w.isCheckable():
                    w.toggled.connect(lambda on, n=name: self._event(n, "toggled", bool(on)))
                else:
                    w.clicked.connect(lambda _=False, n=name: self._event(n, "clicked", None))
            elif isinstance(w, QComboBox):
                w.currentTextChanged.connect(lambda text, n=name: self._event(n, "currentTextChanged", text))
            elif isinstance(w, (QSpinBox, QDoubleSpinBox, QSlider)):
                w.valueChanged.connect(lambda v, n=name: self._debounced(n, "valueChanged", str(v)))
            elif isinstance(w, QListWidget):
                w.itemSelectionChanged.connect(
                    lambda n=name, w=w: self._event(n, "selectionChanged",
                                                    [i.text() for i in w.selectedItems()]))
                w.itemDoubleClicked.connect(
                    lambda item, n=name: self._event(n, "doubleClicked", item.text()))
            elif isinstance(w, QPlainTextEdit):
                w.textChanged.connect(lambda n=name, w=w: self._debounced(n, "textChanged", w.toPlainText()))

    def _debounced(self, name, signal, value):
        if self._applying:
            return
        if self.debounce_ms <= 0:
            self._event(name, signal, value)
            return
        key = (name, signal)
        entry = self._pending.get(key)
        if entry is None:
            timer = QTimer(self)
            timer.setSingleShot(True)
            timer.timeout.connect(lambda k=key: self._flush(k))
            entry = self._pending[key] = [timer, value]
        entry[1] = value
        entry[0].start(self.debounce_ms)

    def _flush(self, key):
        self._event(key[0], key[1], self._pending[key][1])

    def _cancel_pending(self, name):
        # A value SKILL sets is authoritative; a user edit still waiting in
        # the debounce timer would otherwise arrive afterwards and look newer.
        for key, entry in self._pending.items():
            if key[0] == name:
                entry[0].stop()

    # -- input

    def on_line(self, line):
        line = line.strip()
        if not line:
            return
        self.log("<-", line)
        try:
            msg = parse_sexp(line)
            if not isinstance(msg, list) or not msg:
                raise ValueError("message is not a non-empty list")
            self.dispatch(msg)
        except Exception as exc:  # report, never die on one bad message
            self.send("error", f"{type(exc).__name__}: {exc} <- {line[:200]}")

    def dispatch(self, msg):
        cmd, args = msg[0], msg[1:]
        if cmd == "close":
            self._closing_from_skill = True
            self.root.close()
        elif cmd == "raise":
            self.root.raise_()
            self.root.activateWindow()
            force_visible(self.root)
        elif cmd == "title":
            self.root.setWindowTitle(str(args[0] or ""))
        elif cmd in ("set", "items", "enable", "visible"):
            name = args[0]
            w = self.fields.get(name)
            if w is None:
                raise KeyError(f"no widget named {name!r}")
            value = args[1] if len(args) > 1 else None
            if cmd in ("set", "items"):
                self._cancel_pending(name)
            self._applying += 1
            w.blockSignals(True)
            try:
                getattr(self, "_cmd_" + cmd)(w, value)
            finally:
                w.blockSignals(False)
                self._applying -= 1
        else:
            raise ValueError(f"unknown command {cmd!r}")

    def _cmd_enable(self, w, value):
        w.setEnabled(bool(value))

    def _cmd_visible(self, w, value):
        w.setVisible(bool(value))

    def _cmd_items(self, w, value):
        items = ["" if v is None else str(v) for v in (value or [])]
        if isinstance(w, QListWidget):
            w.clear()
            w.addItems(items)
        elif isinstance(w, QComboBox):
            w.clear()
            w.addItems(items)
        else:
            raise TypeError(f"{type(w).__name__} does not take items")

    def _cmd_set(self, w, value):
        if isinstance(w, (QCheckBox, QRadioButton)) or (
                isinstance(w, QAbstractButton) and w.isCheckable()):
            w.setChecked(bool(value))
            return
        text = "" if value is None else str(value) if value is not True else "t"
        if isinstance(w, (QLineEdit, QLabel)):
            w.setText(text)
        elif isinstance(w, QAbstractButton):
            w.setText(text)
        elif isinstance(w, QComboBox):
            w.setCurrentText(text)
        elif isinstance(w, QSpinBox) or isinstance(w, QSlider) or isinstance(w, QProgressBar):
            w.setValue(int(float(text)))
        elif isinstance(w, QDoubleSpinBox):
            w.setValue(float(text))
        elif isinstance(w, QPlainTextEdit):
            w.setPlainText(text)
        elif isinstance(w, QTextEdit):
            w.setPlainText(text)
        elif isinstance(w, QListWidget):
            if value is None:
                w.clearSelection()
                return
            wanted = set(value if isinstance(value, list) else [text])
            for i in range(w.count()):
                item = w.item(i)
                item.setSelected(item.text() in wanted)
        else:
            raise TypeError(f"cannot set a {type(w).__name__}")

    # -- lifecycle

    def on_closed(self):
        if self._closed:
            return
        self._closed = True
        if not self._closing_from_skill:
            self.send("closed")
        QApplication.instance().quit()


class _CloseWatcher(QObject):
    def __init__(self, callback):
        super().__init__()
        self._callback = callback

    def eventFilter(self, obj, event):
        if event.type() == event.Type.Close:
            QTimer.singleShot(0, self._callback)
        return False


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("ui_file")
    ap.add_argument("--encoding", default="utf-8",
                    help="byte encoding on the pipe (Allegro side); default utf-8")
    ap.add_argument("--debounce-ms", type=int, default=80,
                    help="coalesce textChanged/valueChanged bursts; 0 = off")
    ap.add_argument("--on-top", action="store_true", help="keep the form above other windows")
    ap.add_argument("--log", help="append every message in both directions to this file")
    args = ap.parse_args(argv)

    app = QApplication([sys.argv[0]])
    app.setQuitOnLastWindowClosed(False)

    ui = QFile(args.ui_file)
    if not ui.open(QIODevice.OpenModeFlag.ReadOnly):
        sys.stdout.buffer.write((to_skill(["error", f"cannot open {args.ui_file}"]) + "\n").encode())
        sys.stdout.buffer.flush()
        return 2
    loader = QUiLoader()
    root = loader.load(ui)
    ui.close()
    if root is None:
        sys.stdout.buffer.write((to_skill(["error", loader.errorString()]) + "\n").encode())
        sys.stdout.buffer.flush()
        return 2

    writer = StdoutWriter(sys.stdout.buffer)
    writer.broken.connect(app.quit, Qt.ConnectionType.QueuedConnection)
    host = FormHost(root, args.encoding, args.debounce_ms, args.log, writer=writer)
    watcher = _CloseWatcher(host.on_closed)
    root.installEventFilter(watcher)
    if isinstance(root, QDialog):
        root.finished.connect(lambda _=0: host.on_closed())

    reader = StdinReader(args.encoding)
    reader.line.connect(host.on_line, Qt.ConnectionType.QueuedConnection)
    reader.eof.connect(app.quit, Qt.ConnectionType.QueuedConnection)
    reader.start()

    if args.on_top:
        root.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
    root.show()
    force_visible(root)
    host.send("ready", str(QApplication.applicationPid()))
    code = app.exec()
    # Give ("closed") and anything else queued a moment to reach Allegro, but
    # never wait on a pipe nobody reads.
    writer.drain(2.0)
    return code


if __name__ == "__main__":
    code = main()
    # No sys.stdout.flush() here: if the writer thread is stuck in a write it
    # holds the buffer's lock, and flushing would hang on it.
    # The stdin reader thread is still blocked in a read. Normal interpreter
    # shutdown tears PySide objects down under it and dies with 0xC0000005.
    os._exit(code)
