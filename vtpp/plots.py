import numpy as np
import pyqtgraph as pg
from PySide6 import QtCore as C
from PySide6 import QtGui as G
from PySide6 import QtWidgets as W

from .model import IDS, SIGNALS, UNITS, readout
from .widgets import Qt, Splitter, box, label

pg.setConfigOptions(antialias=False, useOpenGL=False)


class TimeAxis(pg.AxisItem):
    """Keep endpoint labels visible when the grid fills the plot."""

    def boundingRect(self):
        return super().boundingRect().adjusted(-18, 0, 18, 0)

    def tickStrings(self, values, scale, spacing):
        return [("0" if abs(v) < 1e-10 * spacing else f"{v * scale:.6g}") for v in values]


class Plot(W.QWidget):
    point = C.Signal(float, bool)

    def __init__(self, i, last, palette, grid, show_peak):
        super().__init__()
        self.i = i
        self.c = palette
        self.peak = show_peak and i == 5
        self.setMinimumHeight(103 if last else 78)
        col = box(self, gap=0)
        row = box(None, True)
        row.addWidget(label(SIGNALS[i], "strong"))
        row.addStretch()
        self.read = label()
        self.read.setAlignment(Qt.AlignRight)
        self.read.setMinimumWidth(0)
        self.read.setSizePolicy(W.QSizePolicy.Ignored, W.QSizePolicy.Preferred)
        row.addWidget(self.read, 20)
        col.addLayout(row)
        self.pw = pg.PlotWidget(background=palette["bg"], axisItems={"bottom": TimeAxis("bottom")})
        self.pw.getPlotItem().layout.setContentsMargins(1, 1, 16, 1)
        col.addWidget(self.pw, 1)
        self.pw.setMinimumSize(80, 45)
        self.pw.setMouseEnabled(False, False)
        self.pw.setMenuEnabled(False)
        self.pw.hideButtons()
        self.pw.setFocusPolicy(Qt.NoFocus)
        self.pw.setViewportUpdateMode(W.QGraphicsView.FullViewportUpdate)
        self.pw.getViewBox().setDefaultPadding(0)
        self.pw.showGrid(x=grid, y=grid, alpha=0.20)
        self.axis = self.pw.getAxis("bottom")
        f = G.QFont()
        f.setPixelSize(11)
        for a in (self.axis, self.pw.getAxis("left")):
            a.enableAutoSIPrefix(False)
            a.setTickFont(f)
            a.setCacheMode(W.QGraphicsItem.DeviceCoordinateCache)
            a.setPen(palette["line"])
            a.setTextPen(palette["sub"])
            a.setStyle(tickLength=-3, autoExpandTextSpace=False)
        self.pw.getAxis("left").setWidth(42)
        self.last = last
        if not last:
            self.axis.setHeight(3)
            self.axis.setStyle(showValues=False)
        else:
            self.axis.setHeight(21)
            self.xcaption = label("", "sub")
            self.xcaption.setFixedHeight(16)
            self.xcaption.setAlignment(Qt.AlignCenter)
            col.addWidget(self.xcaption)
        self.curves = []
        self.dots = []
        self.codes = []
        self.line = pg.InfiniteLine(pen=pg.mkPen(palette["sub"], width=1))
        self.pw.addItem(self.line, ignoreBounds=True)
        self.maximum = pg.ScatterPlotItem(
            symbol="t", size=10, brush=palette["accent"], pen=palette["bg"]
        )
        self.pw.addItem(self.maximum, ignoreBounds=True)
        self.viewport = self.pw.viewport()
        self.viewport.setMouseTracking(True)
        self.viewport.installEventFilter(self)
        self.start = 0
        self.div = 1e3
        self.peak_index = None

    def eventFilter(self, obj, e):
        if obj is self.viewport and e.type() in (
            C.QEvent.MouseMove,
            C.QEvent.MouseButtonPress,
            C.QEvent.MouseButtonRelease,
        ):
            pos = self.pw.mapToScene(e.position().toPoint())
            x = self.pw.getViewBox().mapSceneToView(pos).x()
            self.point.emit(
                self.start + x * self.div, e.type() != C.QEvent.MouseMove or bool(e.buttons())
            )
            return True
        return False

    def draw(self, rows, chosen, left, right, cursor, values, origin, changed, relative, following):
        i = self.i
        c = self.c
        span = right - left
        div = 1e6 if span >= 1e6 else 1 if span < 1000 else 1e3
        dense = following and span > 150000
        if chosen != self.codes or dense != getattr(self, "dense", None):
            self.dense = dense
            for item in self.curves + self.dots:
                self.pw.removeItem(item)
            self.curves = []
            self.dots = []
            self.codes = chosen.copy()
            for j, _ in enumerate(chosen):
                color = c["pens"][j]
                curve = self.pw.plot(
                    pen=pg.mkPen(color, width=1 if dense else 1.65),
                    antialias=not dense,
                    skipFiniteCheck=True,
                )
                self.curves.append(curve)
                dot = pg.ScatterPlotItem(size=7, pen=c["bg"], brush=color)
                self.pw.addItem(dot, ignoreBounds=True)
                self.dots.append(dot)
            changed = True
        if changed:
            self.start = origin
            self.div = div
            if self.last:
                unit = {1: "µs", 1e3: "ms", 1e6: "s"}[div]
                if relative:
                    title = "Time relative to now" if following else "Time relative to pause"
                else:
                    title = "Time from command" if origin else "Elapsed time"
                caption = f"{title} ({unit})"
                if getattr(self, "caption", None) != caption:
                    self.xcaption.setText(caption)
                    self.caption = caption
            x = (rows[:, 0] - origin) / div
            peak = [20, 300, 300, 80, 16, 160, 16][i]
            for j, code in enumerate(chosen):
                y = rows[:, 1 + 7 * IDS.index(code) + i]
                peak = max(peak, np.max(y) * 1.06)
                limit = max(1, len(x) // max(640, self.width()))
                if limit > 1:
                    # Preserve short spikes and local minima in wide views.
                    z = y[: len(y) // limit * limit].reshape(-1, limit)
                    offsets = np.arange(len(z)) * limit
                    ix = np.r_[
                        0,
                        np.sort(np.r_[offsets + z.argmin(axis=1), offsets + z.argmax(axis=1)]),
                        np.arange(z.size, len(y)),
                        len(y) - 1,
                    ]
                    xx, yy = x[ix], y[ix]
                else:
                    xx, yy = x, y
                if i == 0:
                    xx = np.repeat(xx, 2)[1:]
                    yy = np.repeat(yy, 2)[:-1]
                self.curves[j].setData(xx, yy)
                if self.peak and j == 0:
                    pos = y.argmax()
                    self.maximum.setData([x[pos]], [y[pos]])
            self.pw.setXRange((left - origin) / div, (right - origin) / div, padding=0)
            self.pw.setYRange(-0.018 * peak, peak, padding=0)
        self.line.setPos((cursor - origin) / div)
        parts = []
        for j, code in enumerate(chosen):
            v = values[IDS.index(code), i]
            self.dots[j].setData([(cursor - origin) / div], [v])
            decimals = 3 if i == 4 else 2
            prefix = f"{code} &nbsp;" if len(chosen) > 1 else ""
            parts.append(f'<span style="color:{c["pens"][j]}">{prefix}{readout(v, decimals)}</span>')
        self.read.setToolTip(
            "   ".join(f"{p}   {readout(values[IDS.index(p), i], decimals)} {UNITS[i]}" for p in chosen)
        )
        self.read.setText(
            " &nbsp; ".join(parts[: max(1, (self.width() - 190) // 86)])
            + (" &nbsp; …" if len(parts) > max(1, (self.width() - 190) // 86) else "")
            + " "
            + UNITS[i]
        )


class Plots(Splitter):
    def __init__(self, signals, colors, grid, peaks, callback):
        super().__init__(Qt.Vertical)
        self.tracks = []
        for i in signals:
            w = Plot(i, i == signals[-1], colors, grid, peaks)
            self.tracks.append(w)
            self.addWidget(w)
            w.point.connect(callback)
        if not signals:
            self.addWidget(label("Choose plots in Settings.", "sub"))
        self.setSizes([140] * len(signals))
