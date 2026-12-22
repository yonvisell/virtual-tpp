"""Virtual PulseTile desktop monitor."""

import argparse
import dataclasses
import math
import sys
import threading
import time
from pathlib import Path

from PySide6 import QtCore as C
from PySide6 import QtGui as G
from PySide6 import QtWidgets as W

from .history import Snapshot, at, export
from .model import (
    DATA,
    EXAMPLES,
    IDS,
    MAPS,
    UNITS,
    Config,
    command,
    duration,
    duration_text,
    readout,
    time_label,
)
from .plots import Plots
from .receiver import Engine, describe
from .settings import Settings
from .terminal import Terminal
from .widgets import (
    ArrayMap,
    Interval,
    Qt,
    Splitter,
    apply_style,
    box,
    button,
    combo,
    label,
    separator,
    theme,
)


def demonstration(cfg):
    """A separate cold calculation. Never insert samples into the UDP history."""
    text = cfg.address + EXAMPLES["Pulse train"]
    b = cfg.board()
    _, result, edges, end, limit, mode, count, completed, _ = b.receive(0, command(text, cfg))
    rows = cfg.solver().advance(200000, edges)
    ev = dict(
        command=text,
        start_us=0,
        end_us=end,
        limit_C=limit,
        mode=mode,
        requested=count,
        completed=completed,
        result=result,
        origin="example",
    )
    return Snapshot((rows,), (ev,), 0, 200000, cfg)


class CommandEdit(W.QPlainTextEdit):
    submitted = C.Signal()

    def __init__(self):
        super().__init__()
        self.setTabChangesFocus(True)
        self.setFont(G.QFontDatabase.systemFont(G.QFontDatabase.FixedFont))
        self.setSizePolicy(W.QSizePolicy.Expanding, W.QSizePolicy.Fixed)
        self.setAccessibleName("Command")
        self.setToolTip(
            "Edit any pulse, pattern, train, configuration or query. Enter applies it to this simulator."
        )
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setLineWrapMode(W.QPlainTextEdit.WidgetWidth)
        self.document().setDocumentMargin(0)
        self.document().documentLayout().documentSizeChanged.connect(self.fit)
        self.fit()

    def fit(self, *_):
        width = max(100, self.width() - 26)
        height = (
            self.fontMetrics()
            .boundingRect(0, 0, width, 1000, Qt.TextWordWrap, self.toPlainText())
            .height()
        )
        self.setFixedHeight(
            15 + min(max(self.fontMetrics().height(), height), self.fontMetrics().height() * 5)
        )

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if e.oldSize().width() != e.size().width():
            C.QTimer.singleShot(0, self.fit)

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Return, Qt.Key_Enter):
            self.submitted.emit()
            return
        super().keyPressEvent(e)


class Window(W.QMainWindow):
    exported = C.Signal(str)

    def __init__(self, host="127.0.0.1", port=5054, cfg=Config(), demo=True):
        super().__init__()
        self.setWindowTitle("Virtual PulseTile")
        self.compact = False
        self.terminal = None
        self.quiet = False
        self.drawn_at = None
        self.busy_seen = 0
        self.setWindowIcon(G.QIcon(str(DATA / "device.svg")))
        self.resize(1160, 810)
        self.setMinimumSize(834, 625)
        self.dark = False
        self.colors = theme(False)
        self.signals = [0, 1, 2, 5]
        self.grid = True
        self.peak_marker = False
        self.cmap = "Blue"
        self.chosen = [22]
        self.live_span = 2e6
        self.span = 60000.0 if demo else self.live_span
        self.cursor = 38400.0
        self.left = 0.0
        self.origin = 0.0
        self.playing = False
        self.record = None
        self.demo = demo
        self.hold = demonstration(cfg) if demo else None
        self.shown = None
        self.key = None
        self.data = None
        self.focus_event = None
        self.engine = Engine(cfg, host, port)
        self.notice = ""
        self.until = 0.0
        self.frames = 0
        self.invalid_seen = 0
        self.saving = False
        self.guide = None
        self.api = None
        self.setup(host, port)
        self.configure_ui()
        self.fill_example()
        self.timer = C.QTimer(self)
        self.timer.setTimerType(Qt.PreciseTimer)
        self.timer.timeout.connect(self.tick)
        self.timer.start(33)
        self.exported.connect(self.saved)
        self.tick()

    def setup(self, host, port):
        main = W.QWidget()
        self.setCentralWidget(main)
        page = box(main, gap=0)
        self.header = header = box(None, True, gap=8)
        header.setContentsMargins(15, 8, 16, 8)
        page.addLayout(header)
        logo = label()
        logo.setPixmap(self.windowIcon().pixmap(43, 34))
        header.addWidget(logo)
        self.logo = logo
        self.brand = label("Virtual PulseTile", "brand")
        self.brand.setSizePolicy(W.QSizePolicy.Minimum, W.QSizePolicy.Preferred)
        header.addWidget(self.brand)
        header.addWidget(
            label("UDP", "strong", "Local listening address and port for binary OSC commands.")
        )
        self.host = W.QLineEdit(host)
        self.host.setMinimumWidth(93)
        self.host.setMaximumWidth(123)
        self.host.setAccessibleName("UDP address")
        self.host.setToolTip(
            "Local address. Use 127.0.0.1 for this computer or a local interface address for a trusted network."
        )
        self.port = W.QLineEdit(str(self.engine.address[1] if self.engine.address else port))
        self.port.setFixedWidth(61)
        self.port.setAccessibleName("UDP port")
        self.port.setToolTip("Port 1–65535. Press Enter to listen.")
        self.listen = button(
            "Listen",
            "Start or stop UDP reception. The simulation continues. Click Live to freeze the display.",
            self.toggle_network,
        )
        for w in (self.host, label(":", "sub"), self.port, self.listen):
            header.addWidget(w)
        for w in (self.host, self.port):
            w.returnPressed.connect(self.bind)
            w.textEdited.connect(lambda _: self.listen.setText("Apply"))
        header.addStretch()
        self.rx = label("", "sub")
        header.addWidget(self.rx)
        self.terminal_btn = button(
            "Terminal", "Open PulseTile Terminal to check the connection and send commands over UDP", self.open_terminal
        )
        self.compact_btn = button(
            "Array only", "Show the array and UDP controls in a small window", self.toggle_compact
        )
        header.addWidget(self.terminal_btn)
        header.addWidget(self.compact_btn)
        self.settings_btn = button(
            "Settings", "Controller, buffer, model, layout and plots", self.settings
        )
        header.addWidget(self.settings_btn)
        self.help_btn = button("?", "Open user guide and methods", self.help)
        self.help_btn.setObjectName("help")
        header.addWidget(self.help_btn)
        page.addWidget(separator())
        self.problem = label("", "warn")
        self.problem.setWordWrap(True)
        self.problem.setContentsMargins(12, 5, 12, 5)
        self.problem.hide()
        page.addWidget(self.problem)
        bar = self.bar = W.QWidget()
        bar.setObjectName("bar")
        row = box(bar, True, gap=7)
        row.setContentsMargins(15, 7, 14, 7)
        page.addWidget(bar)
        row.addWidget(label("In:", "sub"))
        self.examples = combo([*EXAMPLES, "Custom"], "Command preset", True)
        self.examples.activated.connect(self.fill_example)
        row.addWidget(self.examples)
        row.addWidget(label("Command", "sub"))
        self.api_btn = button("API", "Open the PulseTile command and field reference", self.show_api)
        self.api_btn.setObjectName("api")
        row.addWidget(self.api_btn)
        self.editor = CommandEdit()
        self.editor.submitted.connect(self.submit)
        self.editor.textChanged.connect(self.draft)
        row.addWidget(self.editor, 1)
        self.send = button("↵", "Apply the command to the virtual array", self.submit)
        self.send.setFixedWidth(32)
        row.addWidget(self.send)
        self.save_btn = button("Export", "Save the visible interval or entire buffer", self.export_menu)
        row.addWidget(self.save_btn)
        self.bar_line = separator()
        page.addWidget(self.bar_line)
        self.split = Splitter(Qt.Horizontal)
        page.addWidget(self.split, 1)
        left = W.QWidget()
        left.setMinimumWidth(315)
        self.split.addWidget(left)
        col = box(left, pad=14, gap=6)
        self.map_name = combo(MAPS, "Instantaneous quantity or interval peak", True)
        self.map_name.currentTextChanged.connect(self.refresh)
        col.addWidget(self.map_name)
        self.map = ArrayMap()
        self.map.selected.connect(self.toggle_pixel)
        col.addWidget(self.map, 1)
        self.layout_note = label("", "sub")
        self.layout_note.setWordWrap(True)
        col.addWidget(self.layout_note)
        self.summary = W.QWidget()
        col.addWidget(self.summary)
        col = box(self.summary, gap=6)
        col.addWidget(separator())
        col.addSpacing(3)
        line = box(None, True)
        self.site = label("", "strong")
        self.bounds = label("", "sub")
        line.addWidget(self.site)
        line.addStretch()
        line.addWidget(self.bounds)
        col.addLayout(line)
        self.metrics = []
        for k, title in enumerate(("Peak force", "Peak temperature", "Input energy")):
            line = box(None, True, gap=2)
            line.addWidget(label(title))
            line.addStretch()
            if k < 2:
                v = button(
                    "", "Move to this maximum in the selected interval", lambda _, key=k: self.jump(key)
                )
            else:
                v = label(
                    "",
                    "strong",
                    "Electrical energy delivered between the electrode centers over this interval.",
                )
            line.addWidget(v)
            self.metrics.append(v)
            col.addLayout(line)
        self.legend = label()
        self.legend.setWordWrap(True)
        col.addWidget(self.legend)
        self.split.splitterMoved.connect(self.fit_map)
        self.tracks = None
        page.addWidget(separator())
        self.transport = W.QWidget()
        page.addWidget(self.transport)
        line = box(self.transport, True, gap=6)
        line.setContentsMargins(12, 7, 12, 2)
        self.live_btn = button(
            "Live",
            "Follow the simulation clock. Click again to freeze the display. UDP reception is independent.",
            self.live,
        )
        self.live_btn.setCheckable(True)
        self.live_btn.setObjectName("live")
        self.recent = button(
            "Last command",
            "Inspect the response to the latest drive command in the buffer.",
            self.last_command,
        )
        self.play = button("▶", "Play or pause a snapshot. Reception continues.", self.play_pause)
        self.play.setFixedWidth(32)
        self.speed = combo(["1/500×", "1/100×", "1/20×", "1/10×", "1×"], "Playback speed", True)
        self.speed.setCurrentIndex(1)
        self.rail = Interval()
        self.rail.changed.connect(self.range_changed)
        self.span_edit = W.QLineEdit(self.span_text())
        self.span_edit.setFixedWidth(92)
        self.span_edit.setToolTip(
            "Enter a positive span. Bare values are milliseconds. Supports µs, ms, s, min or h."
        )
        self.span_edit.setAccessibleName("Visible span")
        self.span_edit.editingFinished.connect(self.set_span)
        self.fit = button("Fit", "Show the full retained history", self.fit_data)
        for w in (self.live_btn, self.recent, self.play, self.speed):
            line.addWidget(w)
        line.addWidget(self.rail, 1)
        for w in (label("Span", "sub"), self.span_edit, self.fit):
            line.addWidget(w)
        self.mini = W.QWidget()
        page.addWidget(self.mini)
        mini = box(self.mini, True, gap=5)
        mini.setContentsMargins(10, 7, 10, 6)
        self.small_live = button("Live", self.live_btn.toolTip(), self.live)
        self.small_live.setCheckable(True)
        self.small_live.setObjectName("smallLive")
        mini.addWidget(self.small_live)
        mini.addWidget(button("Last command", self.recent.toolTip(), self.last_command))
        mini.addStretch()
        mini.addWidget(button("Settings", self.settings_btn.toolTip(), self.settings))
        mini.addWidget(button("Expand", "Restore the plots and command editor", self.toggle_compact))
        self.mini.hide()
        line = box(None, True)
        line.setContentsMargins(16, 0, 17, 9)
        page.addLayout(line)
        self.state = label("", "status")
        self.state.setMinimumWidth(0)
        self.state.setSizePolicy(W.QSizePolicy.Ignored, W.QSizePolicy.Preferred)
        self.time = label("", "sub")
        line.addWidget(self.state, 1)
        line.addWidget(self.time)
        line.addSpacing(14)
        self.credit = label("Yon Visell  ·  UCSB", "sub")
        line.addWidget(self.credit)
        self.full_only = [
            self.logo,
            self.brand,
            self.bar,
            self.bar_line,
            self.summary,
            self.terminal_btn,
            self.compact_btn,
            self.settings_btn,
            self.help_btn,
            self.transport,
            self.credit,
            self.rx,
        ]
        self.network_text()
        self.send.setFocus()

    def open_terminal(self):
        if self.terminal is None or not self.terminal.isVisible():
            addr = self.engine.address or (
                "127.0.0.1",
                int(self.port.text())
                if self.port.text().isascii()
                and self.port.text().isdigit()
                and len(self.port.text()) <= 5
                else 5054,
            )
            self.terminal = Terminal(
                "127.0.0.1" if addr[0] == "0.0.0.0" else addr[0], addr[1], self.engine.config.unit
            )
        self.terminal.show()
        self.terminal.raise_()
        self.terminal.activateWindow()
        self.terminal.entry.setFocus()

    def toggle_compact(self):
        if not self.compact:
            self.full_geometry = self.geometry()
            self.full_sizes = self.split.sizes()
        self.compact = not self.compact
        self.setMinimumSize(*((355, 360) if self.compact else (834, 625)))
        self.map.setFixedHeight(120)
        for w in self.full_only + [self.wrapper]:
            w.setVisible(not self.compact)
        self.mini.setVisible(self.compact)
        self.centralWidget().layout().activate()
        if self.compact:
            self.resize(377, 570)
        else:
            self.setGeometry(self.full_geometry)
            self.split.setSizes(self.full_sizes)
        self.fit_map()
        self.refresh()

    def network_text(self):
        active = self.engine.address is not None
        color = G.QColor("#159651" if active else "#dc4141")
        dot = G.QPixmap(32, 32)
        dot.fill(Qt.transparent)
        painter = G.QPainter(dot)
        painter.setRenderHint(G.QPainter.Antialiasing)
        painter.setPen(G.QPen(color, 3))
        if active:
            painter.setBrush(color)
        painter.drawEllipse(C.QRectF(5, 5, 22, 22))
        painter.end()
        self.listen.setIcon(G.QIcon(dot))
        self.listen.setIconSize(C.QSize(14, 14))
        self.listen.setText("Listening" if active else "Listen")
        self.listen.setAccessibleName(
            "Listening. Stop UDP reception" if active else "Listen. Start UDP reception"
        )
        self.problem.setText(self.engine.problem)
        self.problem.setVisible(bool(self.engine.problem))
        if self.compact:
            C.QTimer.singleShot(0, self.fit_map)

    def bind(self):
        try:
            port = int(self.port.text())
            if not 1 <= port <= 65535:
                raise ValueError("Port must be between 1 and 65535.")
            addr = self.engine.rebind(self.host.text().strip(), port)
            self.host.setText(addr[0])
            self.port.setText(str(addr[1]))
            self.network_text()
            self.message(f"Listening on {addr[0]}:{addr[1]}")
        except (RuntimeError, OSError, ValueError) as exc:
            a = self.engine.address
            if a:
                self.host.setText(a[0])
                self.port.setText(str(a[1]))
            self.network_text()
            if not a:
                self.problem.setText(str(exc))
                self.problem.show()
            self.message(str(exc), 8)

    def toggle_network(self):
        if self.engine.address and self.listen.text() != "Apply":
            self.engine.rebind(None, 0)
            self.until = 0
            self.network_text()
        else:
            self.bind()

    def settings(self):
        if hasattr(self, "options"):
            self.options.deleteLater()
        self.options = Settings(self)
        self.options.open()

    def configure(self, d, cfg):
        old = self.engine.history
        self.engine.configure(cfg)
        if self.demo and cfg.mode == "interleave":
            self.hold = demonstration(cfg)
            self.playing = False
            self.origin = 0
        elif old is not self.engine.history or self.demo:
            self.hold = None
            self.demo = False
            self.record = None
            self.playing = False
            self.origin = 0
        elif self.hold and cfg.buffer * 1e6 < self.hold.end - self.hold.start:
            self.hold = dataclasses.replace(self.hold, start=self.hold.end - cfg.buffer * 1e6)
        self.signals = [i for i, b in enumerate(d.signals[:7]) if b.isChecked()]
        self.peak_marker = d.signals[7].isChecked()
        self.cmap = d.cmap.currentText()
        self.grid = d.grid.isChecked()
        self.dark = bool(d.theme.currentIndex())
        self.map.show_ids = d.ids.isChecked()
        self.map.show_values = d.values.isChecked()
        self.colors = theme(self.dark)
        self.configure_ui()
        if self.examples.currentText() != "Custom":
            self.fill_example()
        self.tick()

    def configure_ui(self):
        apply_style(self, self.colors)
        if self.api is not None and self.api.isVisible():
            self.render_api()
        cfg = self.engine.config
        self.map.rows, self.map.cols = cfg.rows, cfg.cols
        self.map.set_colors(self.cmap)
        self.chosen = [p for p in self.chosen if p // 10 <= cfg.rows and p % 10 <= cfg.cols] or [11]
        custom = (cfg.rows, cfg.cols, cfg.pitch) != (3, 3, 4.2)
        self.layout_note.setText(
            f"Layout preview  ·  {cfg.pitch:.3g} mm pitch  ·  3 × 3 model" if custom else ""
        )
        self.layout_note.setVisible(custom)
        wrapper = W.QWidget()
        lay = box(wrapper, gap=0)
        lay.setContentsMargins(9, 12, 16, 7)
        plots = Plots(self.signals, self.colors, self.grid, self.peak_marker, self.probe)
        lay.addWidget(plots)
        if self.tracks is not None:
            sizes = dict(zip([t.i for t in self.tracks.tracks], self.tracks.sizes()))
            old = self.split.replaceWidget(1, wrapper)
            old.deleteLater()
            plots.setSizes([sizes.get(k, 120) for k in self.signals])
        else:
            self.split.addWidget(wrapper)
            self.split.setSizes([345, 815])
            self.split.setStretchFactor(1, 1)
        wrapper.setVisible(not self.compact)
        self.wrapper = wrapper
        self.tracks = plots
        self.fit_map()
        self.key = None

    def fit_map(self, *_):
        if not hasattr(self, "map"):
            return
        cfg = self.engine.config
        h = int((self.map.parentWidget().width() - 28) * cfg.rows / cfg.cols) + 43
        if self.compact:
            # Let the layout reserve exactly the space used by the controls and any UDP warning.
            self.map.setMinimumHeight(110)
            self.map.setMaximumHeight(max(110, h))
        else:
            self.map.setFixedHeight(max(110, min(h, self.height() - 390)))

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.header.setSpacing(5 if not self.compact and self.width() < 940 else 8)
        C.QTimer.singleShot(0, self.fit_map)

    def fill_example(self, *_):
        key = self.examples.currentText()
        if key == "Custom":
            self.editor.setFocus()
            self.editor.selectAll()
            return
        self.editor.blockSignals(True)
        self.editor.setPlainText(self.engine.config.address + EXAMPLES[key])
        self.editor.blockSignals(False)
        self.editor.fit()

    def draft(self):
        self.examples.setCurrentText("Custom")
        self.editor.fit()

    def submit(self):
        try:
            packet = command(self.editor.toPlainText(), self.engine.config)
            reply, status, event = self.engine.submit(packet)
            if reply:
                self.message(describe(reply), 7)
                return
            if status == "busy":
                raise ValueError("Controller busy. Drive command ignored.")
            if not event:
                raise ValueError("Command rejected. Check array ID, mode, levels and timing.")
            self.demo = False
            self.hold = None
            self.playing = False
            self.record = event
            self.notice = ""
            self.until = 0
            self.origin = event["start_us"]
            self.span = max(60000, event["end_us"] - self.origin + 20000)
        except (ValueError, RuntimeError, OverflowError, UnicodeError) as exc:
            self.message(str(exc), 7)

    def toggle_pixel(self, code, multi):
        if not multi:
            self.chosen = [code]
        elif code in self.chosen:
            if len(self.chosen) > 1:
                self.chosen.remove(code)
        else:
            self.chosen.append(code)
        self.refresh()

    def refresh(self, *_):
        self.key = None
        if hasattr(self, "timer"):
            self.tick()

    def message(self, txt, seconds=4):
        self.notice = txt
        self.until = time.perf_counter() + seconds
        self.state.setText(txt)
        self.state.setToolTip(txt)

    def freeze(self):
        if self.hold is None:
            snap = self.engine.history.snapshot()
            if not snap.blocks:
                return False
            self.hold = snap
            self.record = None
        self.playing = False
        return True

    def live(self):
        if self.hold is None and self.record is None:
            self.freeze()
        else:
            self.demo = False
            self.until = 0
            self.hold = None
            self.record = None
            self.span = self.live_span
            self.origin = 0
            self.playing = False
        self.refresh()

    def last_command(self):
        event = self.engine.last_command
        if not event:
            if self.demo:
                self.range_changed(0, min(self.hold.end, self.span))
                return
            self.message("No drive command in the buffer.")
            return
        snap = self.engine.history.snapshot()
        if event["start_us"] < snap.start:
            self.message("The latest command is older than the buffer.")
            return
        self.playing = False
        self.demo = False
        self.origin = event["start_us"]
        self.span = max(60000, event["end_us"] - self.origin + 20000)
        self.left = self.origin
        if snap.end <= event["end_us"] + 20000:
            self.record = event
            self.hold = None
        else:
            self.hold = snap
            self.record = None
            self.cursor = min(snap.end, event["end_us"] + 8000)
        self.refresh()

    def span_text(self):
        return duration_text(float(f"{self.span * 1e-6:.3g}"))

    def set_span(self):
        try:
            if not self.span_edit.isModified() and self.span_edit.text() == self.span_text():
                return
            self.span = duration(self.span_edit.text()) * 1e6
            if self.hold is None and not self.record:
                self.live_span = self.span
            if self.hold:
                self.left = max(
                    self.hold.start, min(self.cursor - self.span * 0.5, self.hold.end - self.span)
                )
        except ValueError as exc:
            self.message(str(exc))
        self.span_edit.setText(self.span_text())
        self.refresh()

    def fit_data(self):
        if self.freeze():
            self.range_changed(self.hold.start, self.hold.end)

    def range_changed(self, l, r):
        if not self.freeze() or r <= l:
            return
        self.left = l
        self.span = r - l
        self.cursor = max(l, min(self.cursor, r))
        self.refresh()

    def jump(self, i):
        if self.data is None:
            return
        ix = self.data[:, 1 + 7 * IDS.index(self.chosen[0]) + (5 if i == 0 else 2)].argmax()
        self.probe(self.data[ix, 0], True)

    def probe(self, t, click):
        if self.data is None or (not click and (self.playing or self.hold is None)):
            return
        if click and not self.freeze():
            return
        self.cursor = max(self.data[0, 0], min(self.data[-1, 0], t))
        self.tick()

    def play_pause(self):
        if self.playing:
            self.playing = False
            self.tick()
            return
        was_live = self.hold is None
        if not self.freeze():
            return
        if was_live or self.cursor >= min(self.left + self.span, self.hold.end) - 0.01:
            self.cursor = self.left
        if self.map_name.currentText() == "Peak force":
            self.map_name.setCurrentText("Blocked force")
        if self.map_name.currentText() == "Peak temperature":
            self.map_name.setCurrentText("Local wire maximum")
        self.playing = True
        self.last = time.perf_counter()
        self.tick()

    def tick(self):
        e = self.engine
        now = time.perf_counter()
        if self.demo and e.last_command and e.last_command["origin"] == "udp":
            self.hold = None
            self.demo = False
            self.playing = False
            self.span = self.live_span
            self.origin = 0
        if self.record is not None:
            r = self.record
            if e.history.end < r["start_us"]:
                return
            self.span = max(self.span, r["end_us"] - r["start_us"] + 16000)
            self.left = r["start_us"]
            if e.history.end >= self.left + min(self.span, max(60000, r["end_us"] - self.left + 20000)):
                self.hold = e.history.snapshot()
                self.cursor = r["end_us"] + 5000
                self.record = None
        if self.hold is None:
            snap = e.history.snapshot(self.span)
            if not snap.blocks:
                return
            if not self.record:
                self.left = max(snap.start, snap.end - self.span)
            self.cursor = snap.end
        else:
            snap = self.hold
            if self.playing:
                self.cursor += (
                    (now - self.last) * 1e6 * [0.002, 0.01, 0.05, 0.1, 1][self.speed.currentIndex()]
                )
                self.last = now
                if self.cursor >= snap.end:
                    self.playing = False
                    self.cursor = snap.end
                if self.cursor > self.left + self.span:
                    self.left = self.cursor - self.span
        self.left = (
            max(snap.start, min(self.left, max(snap.start, snap.end - self.span)))
            if self.hold and not self.origin
            else max(snap.start, min(self.left, snap.end))
        )
        right = min(snap.end, self.left + self.span)
        self.cursor = max(self.left, min(self.cursor, right))
        self.shown = snap
        # Keep all sample times absolute. Only the plotting transform moves.
        self.relative = not self.demo and not self.origin and self.record is None
        self.following = self.relative and self.hold is None
        self.zero = snap.end if self.relative else self.origin
        axis_left = min(self.left, snap.end - self.span) if self.relative else self.left
        key = (self.left, right, id(self.tracks), self.span, self.zero, self.following)
        if self.key is None:
            self.quiet = False
        changed = self.key != key
        self.key = key
        if changed:
            self.data = snap.slice(self.left, right)
        rows = self.data
        if rows is None:
            return
        values = at(rows, self.cursor)[1:].reshape(9, 7)
        # Never repaint an unchanged snapshot. Once every visible sample has
        # cooled, only the time transform and network status need updating.
        repaint = changed or self.cursor != self.drawn_at
        if (
            repaint
            and self.following
            and self.quiet
            and rows.shape[0] > 1
            and self.data[-1, 0] - self.data[0, 0] >= self.span - 1e-6
        ):
            if (
                not self.data[-1, 7::7].any()
                and abs(self.data[0, 3::7] - 25).max() < 1e-5
                and abs(self.data[0, 6::7]).max() < 1e-5
                and self.drawn_at is not None
            ):
                repaint = False
                for track in self.tracks.tracks:
                    track.start = self.zero
        if repaint:
            self.update_map(rows, values, changed)
            self.quiet = (
                self.following
                and rows[-1, 0] - rows[0, 0] >= self.span - 1e-6
                and not self.peaks[:, 0].any()
                and self.peaks[:, 2].max() < 25.00001
                and self.peaks[:, 5].max() < 1e-5
            )
            self.drawn_at = self.cursor
        for track in () if self.compact or not repaint else self.tracks.tracks:
            track.draw(
                rows,
                self.chosen,
                axis_left,
                axis_left + self.span,
                self.cursor,
                values,
                self.zero,
                changed,
                self.relative,
                self.following,
            )
        self.rail.caption = (
            "Example history" if self.demo else "Buffer · " + duration_text(e.config.buffer)
        )
        self.rail.zero = self.zero
        self.rail.set_range(
            snap.start if self.hold else e.history.start, snap.end, self.left, right, self.cursor
        )
        self.play.setText("Ⅱ" if self.playing else "▶")
        self.live_btn.setChecked(self.hold is None and not self.record)
        self.small_live.setChecked(self.live_btn.isChecked())
        paused = bool(self.hold) and not self.demo
        self.live_btn.setText("Resume live" if paused else "Live")
        self.small_live.setText("Resume" if paused else "Live")
        if e.busy != self.busy_seen:
            self.busy_seen = e.busy
            self.message("Drive ignored while the previous command was playing.", 3)
        if not self.span_edit.hasFocus():
            self.span_edit.setText(self.span_text())
        self.time.setText("" if self.following else time_label(self.cursor - self.zero))
        count = str(e.received) if self.width() < 940 else f"{e.received} received"
        self.rx.setText(("● " if e.elapsed() - e.last_rx < 150000 else "○ ") + count)
        self.rx.setToolTip(
            f"{e.received} UDP datagrams. {e.invalid} invalid. {e.busy} ignored while busy."
        )
        if e.invalid != self.invalid_seen:
            self.invalid_seen = e.invalid
            self.message(e.rejection, 6)
        if e.error:
            self.state.setText(e.error)
        elif now > self.until:
            self.status()
        self.frames += 1

    def update_map(self, rows, values, changed):
        name = self.map_name.currentText()
        k = MAPS[name]
        if changed:
            self.peaks = rows[:, 1:].reshape(len(rows), 9, 7).max(axis=0)
            ix = IDS.index(self.chosen[0])
            self.site.setText("Pixel " + str(self.chosen[0]))
            self.bounds.setText(
                "Last " + time_label(self.span)
                if self.following
                else f"{time_label(rows[0, 0] - self.zero)} to {time_label(rows[-1, 0] - self.zero)}"
            )
            for j, q in enumerate((5, 2)):
                y = rows[:, 1 + 7 * ix + q]
                m = y.argmax()
                peak = f"{readout(y[m])} {UNITS[q]}"
                if not self.following and readout(y[m]) != readout(y.min()):
                    peak += "  ·  " + time_label(rows[m, 0] - self.zero)
                self.metrics[j].setText(peak)
            self.metrics[2].setText(f"{readout(rows[-1, 7 + 7 * ix])} mJ")
            self.legend.setText(
                " &nbsp; ".join(
                    f'<span style="color:{self.colors["pens"][j]}">━ {p}</span>'
                    for j, p in enumerate(self.chosen)
                )
                if len(self.chosen) > 1
                else ""
            )
            self.map.top = max(
                (20, 300, 300, 80, 16, 160, 16)[k], math.ceil(self.peaks[:, k].max() / 4) * 4
            )
        self.map.chosen = self.chosen
        self.map.values = (self.peaks if name.startswith("Peak") else values)[:, k]
        self.map.selected_name = name
        self.map.update()

    def status(self):
        e = self.engine
        lag = (e.elapsed() - e.history.end) / 1000
        cfg = self.shown.config
        status = "Example" if self.demo else "Snapshot" if self.hold else "Live"
        info = f"{status}   ·   {readout(cfg.limit)} °C limit   ·   " + (
            "Interleaved" if cfg.mode == "interleave" else "Synchronous"
        )
        drive = next(
            (
                x
                for x in reversed(self.shown.events)
                if "requested" in x and x["end_us"] >= self.left and x["start_us"] <= self.data[-1, 0]
            ),
            None,
        )
        if drive and drive["end_us"] <= self.shown.end and drive["result"] != "complete":
            reason = drive["result"].replace("_", " ").capitalize()
            info += "   ·   " + reason
            if not self.following:
                info += " at " + time_label(drive["end_us"] - self.zero)
            if drive["requested"] > 1:
                info += f"   ·   {drive['completed']} of {drive['requested']} repetitions completed"
        if self.demo and e.address:
            info = "Example   ·   Waiting for a drive command" + (
                "" if self.compact else f"   ·   {readout(cfg.limit)} °C limit"
            )
        elif self.compact:
            info = f"{status}   ·   {e.received} received   ·   {readout(cfg.limit)} °C limit"
        if (
            self.hold
            and not self.demo
            and e.last_command
            and e.last_command["start_us"] > self.hold.end
        ):
            info = (
                "New input · Click Resume"
                if self.compact
                else "Snapshot   ·   New input received. Click Resume live or Last command."
            )
        if not e.address:
            info = "UDP offline   ·   " + info
        if e.history.truncated:
            info += "   ·   Memory limit reached"
        if lag > 80:
            info += f"   ·   Simulation behind by {lag:.0f} ms"
        if (cfg.limit, cfg.mode) != (e.config.limit, e.config.mode):
            info += f"   ·   Next command {readout(e.config.limit)} °C, {e.config.mode}"
        self.state.setText(info)
        self.state.setToolTip((drive["command"] + "\n" if drive else "") + info)

    def export_menu(self):
        if not self.freeze():
            return
        self.tick()
        if hasattr(self, "menu"):
            self.menu.deleteLater()
        self.menu = W.QMenu(self)
        for title, a, b in [
            ("Visible interval", self.data[0, 0], self.data[-1, 0]),
            ("Entire buffer", self.hold.start, self.hold.end),
        ]:
            group = self.menu.addMenu(f"{title}   ·   {duration_text((b - a) * 1e-6)}")
            for name, k in [
                ("Samples, peaks and commands · JSON", "json"),
                ("Time series · CSV", "series"),
                ("Power intervals · CSV", "power"),
            ]:
                group.addAction(name, lambda checked=False, l=a, r=b, kind=k: self.save(l, r, kind))
        self.menu.popup(self.save_btn.mapToGlobal(C.QPoint(0, self.save_btn.height())))

    def save(self, l, r, kind):
        suffix = "json" if kind == "json" else "csv"
        path, _ = W.QFileDialog.getSaveFileName(
            self,
            "Export nine pixels",
            f"TPP-{kind}-{int(l)}-{int(r)}.{suffix}",
            f"{suffix.upper()} (*.{suffix})",
        )
        if not path:
            return
        snap = self.hold

        def write():
            try:
                export(snap, l, r, path, kind)
                msg = "Saved " + Path(path).name
            except Exception as exc:
                msg = "Export failed · " + str(exc)
            self.exported.emit(msg)

        self.saving = True
        self.save_btn.setEnabled(False)
        self.message("Saving…", 3600)
        threading.Thread(target=write, name="Export").start()

    def saved(self, msg):
        self.saving = False
        self.save_btn.setEnabled(True)
        self.message(msg, 8)

    def render_api(self):
        bar = self.reference.verticalScrollBar()
        scroll = bar.value()
        html = (DATA / "API.html").read_text(encoding="utf8")
        self.reference.setHtml(html.replace("#154f70", self.colors["accent"]))
        bar.setValue(scroll)

    def api_section(self, anchor):
        self.reference.scrollToAnchor(anchor)
        bar = self.reference.verticalScrollBar()
        if bar.value() < bar.maximum():
            bar.setValue(bar.value() - 18)

    def show_api(self):
        if self.api is None:
            self.api = W.QDialog(self, Qt.Window)
            self.api.setWindowTitle("PulseTile API")
            self.api.resize(740, 780)
            layout = box(self.api, gap=0)
            nav = box(None, True, gap=6)
            nav.setContentsMargins(18, 10, 18, 10)
            layout.addLayout(nav)
            layout.addWidget(separator())
            self.reference = W.QTextBrowser()
            self.reference.document().setDocumentMargin(20)
            self.reference.setAccessibleName("PulseTile API reference")
            layout.addWidget(self.reference, 1)
            for title, anchor in (
                ("Drive commands", "drive"),
                ("Configuration and queries", "config"),
                ("USB setup", "usb"),
            ):
                jump = button(title, "Jump to " + title)
                jump.clicked.connect(lambda _, a=anchor: self.api_section(a))
                nav.addWidget(jump)
            nav.addStretch()
        if not self.api.isVisible():
            self.render_api()
            self.reference.verticalScrollBar().setValue(0)
        if self.api.isMinimized():
            self.api.showNormal()
        else:
            self.api.show()
        self.api.raise_()
        self.api.activateWindow()
        self.reference.setFocus()

    def help(self):
        if self.guide is None:
            self.guide = W.QTextBrowser(self)
            self.guide.setWindowFlags(Qt.Window)
            self.guide.setWindowTitle("Virtual PulseTile   ·   Guide and methods")
            self.guide.resize(780, 800)
            self.guide.document().setDocumentMargin(26)
            self.guide.setHtml((DATA / "guide.html").read_text(encoding="utf8"))
        self.guide.show()
        self.guide.raise_()
        self.guide.activateWindow()

    def closeEvent(self, e):
        if self.saving:
            self.message("Finishing export…")
            e.ignore()
            return
        self.timer.stop()
        if self.terminal:
            self.terminal.close()
        self.engine.close()
        super().closeEvent(e)


def main():
    parser = argparse.ArgumentParser(description="Virtual PulseTile")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=5054)
    parser.add_argument("--cells", type=int, default=21)
    parser.add_argument("--unit", type=int, default=1)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--smoke-test", action="store_true")
    args = parser.parse_args()
    app = W.QApplication.instance() or W.QApplication(["Virtual PulseTile"])
    app.setApplicationName("Virtual PulseTile")
    app.setStyle("Fusion")
    win = Window(
        args.host,
        0 if args.smoke_test else args.port,
        Config(cells=args.cells, unit=args.unit),
        not args.live,
    )
    win.show()
    if args.smoke_test:
        from .smoke import check

        try:
            check(win, app)
        finally:
            win.close()
        return 0
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
