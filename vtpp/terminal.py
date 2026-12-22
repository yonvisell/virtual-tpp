"""A small OSC sender. This window never opens a simulation or a listening port."""

import ipaddress
import re
import socket
import time
import struct

from PySide6 import QtCore as C, QtWidgets as W

from . import client
from .protocol import encode

Qt = C.Qt
ARRAY_ADDRESS = re.compile(r"^/tpp/ta/([1-9][0-9]*)(?=/|\s|$)")


class Terminal(W.QWidget):
    def __init__(self, host="127.0.0.1", port=5054, unit=1):
        super().__init__()
        self.setWindowTitle("PulseTile Terminal")
        self.resize(460, 215)
        self.setMinimumSize(330, 182)
        self.setStyleSheet("""
            QWidget {background: white; color:#141d24; font-size:13px;}
            QPushButton {border:1px solid #c7cfd7; border-radius:4px; padding:4px 7px;}
            QPushButton:hover {background:#f5f7f9;}
            QPushButton:focus, QPushButton:pressed {border-color:#006d91;}
            #hint {color:#526270; font-size:12px;}
            QLineEdit {border:1px solid #c7cfd7; border-radius:4px; padding:5px;}
            QLineEdit:focus {border-color:#006d91;}
            QPlainTextEdit, #entry, #prompt {font-family:Menlo,Consolas,monospace; font-size:13px;}
            QPlainTextEdit {border:0; border-top:1px solid #d8dfe5; color:#435463;}
            #prompt {color:#006d91; font-weight:bold;}
        """)
        col = W.QVBoxLayout(self)
        col.setContentsMargins(10, 9, 10, 9)
        row = W.QHBoxLayout()
        self.host = W.QLineEdit(host)
        self.host.setAccessibleName("UDP destination")
        self.host.setToolTip("Destination IPv4 address. Use 127.0.0.1 for this computer.")
        self.port = W.QLineEdit(str(port))
        self.port.setAccessibleName("UDP port")
        self.port.setFixedWidth(68)
        row.addWidget(W.QLabel("UDP"))
        row.addWidget(self.host, 1)
        row.addWidget(W.QLabel("Port"))
        row.addWidget(self.port)
        col.addLayout(row)
        self.unit = unit
        actions = W.QHBoxLayout()
        self.check = W.QPushButton("Check connection")
        self.check.setToolTip("Request the array status without sending a pulse.")
        self.check.clicked.connect(self.check_connection)
        actions.addWidget(self.check)
        actions.addStretch()
        hint = W.QLabel("Enter sends  ·  ↑ ↓ history")
        hint.setObjectName("hint")
        actions.addWidget(hint)
        col.addLayout(actions)
        self.output = W.QPlainTextEdit()
        self.output.setReadOnly(True)
        self.output.setPlaceholderText("Sent commands and replies appear here.")
        self.output.setMaximumBlockCount(250)
        self.output.setFocusPolicy(Qt.ClickFocus)
        col.addWidget(self.output, 1)
        line = W.QHBoxLayout()
        prompt = W.QLabel("›")
        prompt.setObjectName("prompt")
        line.addWidget(prompt)
        self.entry = W.QLineEdit()
        self.entry.setObjectName("entry")
        self.entry.setAccessibleName("OSC command")
        self.entry.setToolTip(
            "Enter sends one command. Up and Down recall messages. Ctrl+L clears the log."
        )
        self.entry.setPlaceholderText(f"/tpp/ta/{unit}/status")
        self.entry.installEventFilter(self)
        self.entry.returnPressed.connect(self.send)
        self.host.returnPressed.connect(self.entry.setFocus)
        self.port.returnPressed.connect(self.entry.setFocus)
        line.addWidget(self.entry, 1)
        col.addLayout(line)
        self.entry.setText(f"/tpp/ta/{unit} 1.0 3.0 22")
        self.entry.selectAll()
        self.entry.setFocus()
        self.history = []
        self.index = 0
        self.draft = ""
        self.pending = {}
        self.timer = C.QTimer(self)
        self.timer.setInterval(15)
        self.timer.timeout.connect(self.collect)

    def eventFilter(self, obj, event):
        if obj is self.entry and event.type() == C.QEvent.KeyPress:
            if event.key() == Qt.Key_L and event.modifiers() & Qt.ControlModifier:
                self.output.clear()
                return True
            if event.key() in (Qt.Key_Up, Qt.Key_Down):
                if self.index == len(self.history):
                    self.draft = self.entry.text()
                self.index = max(
                    0, min(len(self.history), self.index + (-1 if event.key() == Qt.Key_Up else 1))
                )
                self.entry.setText(
                    self.history[self.index] if self.index < len(self.history) else self.draft
                )
                return True
        return super().eventFilter(obj, event)

    def check_connection(self):
        # Address the array in the draft without changing the draft or command history.
        match = ARRAY_ADDRESS.match(self.entry.text().strip())
        unit = match[1] if match else self.unit
        self.transmit(f"/tpp/ta/{unit}/status")
        self.entry.setFocus()

    def send(self):
        raw = self.entry.text().strip()
        if not self.transmit(raw):
            self.entry.selectAll()
            return
        if not self.history or self.history[-1] != raw:
            self.history.append(raw)
            del self.history[:-100]
        self.index = len(self.history)
        self.entry.clear()

    def transmit(self, raw):
        if not raw:
            return False
        try:
            match = ARRAY_ADDRESS.match(raw)
            if not match or int(match[1]) > 2147483647:
                raise ValueError("Begin with /tpp/ta/1 or another valid array ID.")
            data = encode(raw, match[0])
            host = self.host.text().strip().lower().removeprefix("udp://")
            ip = str(ipaddress.IPv4Address("127.0.0.1" if host == "localhost" else host))
            text = self.port.text().strip()
            if not text.isascii() or not text.isdigit() or len(text) > 5 or not 1 <= int(text) <= 65535:
                raise ValueError("Enter a UDP port between 1 and 65535.")
            port = int(text)
            path = raw.split()[0]
            query = path not in (match[0], match[0] + "/pattern", match[0] + "/train")
            if query and len(self.pending) >= 32:
                raise ValueError("Wait for pending replies.")
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                sock.setblocking(False)
                sock.connect((ip, port))
                sock.send(data)
                if query:
                    self.pending[sock] = (time.monotonic() + 1, path)
                    self.timer.start()
            finally:
                if sock not in self.pending:
                    sock.close()
        except (ValueError, OverflowError, OSError) as exc:
            self.output.appendPlainText(f"Not sent · {exc}")
            return False
        self.unit = int(match[1])
        self.output.appendPlainText(f"Sent   {raw}")
        return True

    def collect(self):
        for sock, (end, path) in list(self.pending.items()):
            try:
                data = sock.recv(1024)
                addr, tags, args = client.unpack(data)
                if addr != path:
                    raise ValueError("Unexpected reply address")
                if path.endswith("/status"):
                    expected = ",iis" if path.endswith("/train/status") else ",siiiffs"
                    if tags != expected:
                        raise ValueError("Unexpected status reply")
                if tags == ",siiiffs":
                    msg = f"{args[0]} · {args[3]} wires · {args[4]:.3g} V · {args[5]:g} °C · {args[6]}"
                elif path.endswith("/train/status") and tags == ",iis":
                    msg = f"{args[1]} of {args[0]} repetitions · {args[2]}"
                else:
                    msg = " ".join(f"{v:.3g}" if isinstance(v, float) else str(v) for v in args)
                self.output.appendPlainText("Reply  " + msg)
            except BlockingIOError:
                if time.monotonic() < end:
                    continue
                self.output.appendPlainText(
                    "No reply · Check Listening, destination, port and array ID."
                )
            except (ConnectionRefusedError, ConnectionResetError):
                self.output.appendPlainText("No reply · Check Listening, destination and port.")
            except (OSError, ValueError, IndexError, TypeError, struct.error) as exc:
                self.output.appendPlainText(f"No valid reply · {exc}")
            sock.close()
            del self.pending[sock]
        if not self.pending:
            self.timer.stop()

    def closeEvent(self, event):
        self.timer.stop()
        for sock in self.pending:
            sock.close()
        self.pending.clear()
        super().closeEvent(event)


def main():
    import sys

    app = W.QApplication(["PulseTile Terminal"])
    app.setStyle("Fusion")
    win = Terminal()
    win.show()
    if "--smoke-test" in sys.argv:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as check:
            check.bind(("127.0.0.1", 0))
            check.settimeout(2)
            win.port.setText(str(check.getsockname()[1]))
            win.check.click()
            packet, origin = check.recvfrom(1024)
            path = "/tpp/ta/1/status"
            if packet != client.message(path, ""):
                raise RuntimeError("Incorrect terminal status request")
            reply = client.message(path, "siiiffs", "ready", 1, 0, 4, 5.8, 700, "interleave")
            check.sendto(reply, origin)
            deadline = time.monotonic() + 2
            while win.pending and time.monotonic() < deadline:
                app.processEvents()
                time.sleep(0.005)
            if "Reply  ready" not in win.output.toPlainText():
                raise RuntimeError("Terminal status check failed")
            win.entry.returnPressed.emit()
            if check.recv(1024) != client.pulse("/tpp/ta/1", 1.0, 3.0, [22]) or win.grab().isNull():
                raise RuntimeError("Terminal loopback failed")
        return 0
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
