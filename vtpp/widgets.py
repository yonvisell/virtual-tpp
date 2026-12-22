"""The array is both the map and the signal selector."""

import math

import numpy as np
from PySide6 import QtCore as C
from PySide6 import QtGui as G
from PySide6 import QtWidgets as W

from .model import IDS, MAPS, UNITS, readout, time_label

Qt = C.Qt
COLORS = {
    "Blue": "eff5f8 cde4ec 91c6db 529fc4 216e9b 104675 10294a",
    "Viridis": "440154 443983 31688e 21918c 35b779 90d743 fde725",
    "Inferno": "09071c 38106c 782281 bc3754 ed6925 fbb61a fcffa4",
    "Jet": "000080 002bff 00d5ff 7fff80 ffda00 ff2b00 800000",
}


def theme(dark):
    return (
        dict(
            bg="#000000",
            fg="#f7f8fa",
            sub="#b6bcc5",
            line="#34383f",
            wash="#101216",
            accent="#85d5ec",
            warn="#ffb276",
            pens=[
                "#d2e8f6",
                "#ffb567",
                "#63ddba",
                "#cc96ff",
                "#ff888c",
                "#ded170",
                "#62b4ff",
                "#eca8d3",
                "#a9c78f",
            ],
        )
        if dark
        else dict(
            bg="#ffffff",
            fg="#101418",
            sub="#57616d",
            line="#d8dfe5",
            wash="#f5f7f9",
            accent="#006d91",
            warn="#97420a",
            pens=[
                "#143c54",
                "#bc5300",
                "#007664",
                "#8345ac",
                "#b82942",
                "#827100",
                "#2561c4",
                "#a33676",
                "#476837",
            ],
        )
    )


def apply_style(parent, p):
    bg, fg, sub, line, wash, accent, warn = (
        p[k] for k in ("bg", "fg", "sub", "line", "wash", "accent", "warn")
    )
    parent.setStyleSheet(f"""
    QWidget {{background:{bg}; color:{fg};font-size:13px;}}
    QLabel#sub,QLabel#status {{color:{sub};font-size:12px;}}
    QLabel#brand {{font-size:18px;font-weight:650;}}
    QLabel#strong {{font-weight:600;}}
    QFrame#separator {{background:{line};border:0px;max-height:1px;min-height:1px;}}
    QWidget#bar,QWidget#bar QLabel {{background:{wash};}}
    QLabel#warn {{color:{warn};}}
    QPushButton,QToolButton,QComboBox,QLineEdit,QPlainTextEdit,QSpinBox,QDoubleSpinBox {{
      padding:5px 7px; border:1px solid {line};border-radius:5px;min-height:17px;selection-color:{bg};selection-background-color:{accent};}}
    QPushButton,QToolButton,QComboBox#flat {{border:1px solid {line};background:transparent;}}
    QPushButton:hover,QComboBox:hover,QToolButton:hover,QPushButton:checked {{background:{wash};border-color:{sub};}}
    QPushButton:focus,QComboBox:focus,QLineEdit:focus,QPlainTextEdit:focus,QSpinBox:focus,QDoubleSpinBox:focus {{border-color:{accent};}}
    QPushButton#primary {{background:{fg};color:{bg};font-weight:550;}}
    QPushButton#smallLive:checked,QPushButton#live:checked {{color:{accent};border-color:{accent};font-weight:600;}}
    QPushButton#api {{font-size:11px;font-weight:600;padding:2px 5px;min-height:16px;color:{accent};}}
    QPushButton#help {{border:1px solid {sub};border-radius:11px;min-width:20px;min-height:20px;max-width:20px;max-height:20px;padding:0;}}
    QPushButton:disabled {{color:{sub};}}

    QComboBox QAbstractItemView,QMenu {{background:{bg};color:{fg};border:1px solid {line};selection-background-color:{wash};selection-color:{fg};padding:4px;}}
    QMenu::item {{padding:6px 14px;}}
    QMenu::item:selected {{background:{wash};}}
    QSplitter::handle {{background:{bg};}}
    QSplitter::handle:hover {{background:{line};}}
    QToolTip {{background:{fg};color:{bg};border:none;padding:5px;}}
    QCheckBox {{spacing:6px;}}
    QTextBrowser {{border:0;}}
    """)


def label(txt="", style="", tip=""):
    w = W.QLabel(txt)
    w.setObjectName(style)
    w.setToolTip(tip)
    return w


def separator():
    w = W.QFrame()
    w.setObjectName("separator")
    w.setFixedHeight(1)
    return w


def button(txt, tip, callback=None):
    w = W.QPushButton(txt)
    w.setToolTip(tip)
    w.setCursor(Qt.PointingHandCursor)
    w.setAccessibleName(tip or txt)
    w.setAutoDefault(False)
    if callback:
        w.clicked.connect(callback)
    return w


def combo(items, tip, flat=False):
    w = W.QComboBox()
    w.addItems(list(items))
    w.setToolTip(tip)
    w.setAccessibleName(tip)
    if flat:
        w.setObjectName("flat")
    return w


def box(widget=None, h=False, pad=0, gap=6):
    layout = W.QHBoxLayout(widget) if h else W.QVBoxLayout(widget)
    layout.setContentsMargins(pad, pad, pad, pad)
    layout.setSpacing(gap)
    return layout


class Grip(W.QSplitterHandle):
    def paintEvent(self, event):
        super().paintEvent(event)
        p = G.QPainter(self)
        p.setPen(Qt.NoPen)
        p.setBrush(G.QColor(self.window().colors["line"]))
        x, y = self.width() // 2, self.height() // 2
        if self.orientation() == Qt.Horizontal:
            p.drawRect(x, 0, 1, self.height())
            p.setBrush(G.QColor(self.window().colors["sub"]))
            p.drawRoundedRect(x - 1, y - 16, 3, 32, 1, 1)
        else:
            p.drawRoundedRect(x - 16, y - 1, 32, 2, 1, 1)


class Splitter(W.QSplitter):
    def __init__(self, orientation):
        super().__init__(orientation)
        self.setChildrenCollapsible(False)
        self.setHandleWidth(10)

    def createHandle(self):
        return Grip(self.orientation(), self)


class ArrayMap(W.QWidget):
    selected = C.Signal(int, bool)

    def __init__(self):
        super().__init__()
        self.setMinimumSize(192, 208)
        self.setMouseTracking(True)
        self.setAccessibleName("Select pixels. Shift-click to add or remove a pixel.")
        self.values = np.full(9, np.nan)
        self.chosen = [22]
        self.selected_name = "Blocked force"
        self.rows = self.cols = 3
        self.top = 160
        self.show_ids = self.show_values = True
        self.set_colors("Blue")

    def set_colors(self, name):
        self.cmap = [G.QColor("#" + v) for v in COLORS[name].split()]
        self.update()

    def rects(self):
        gap = 5 if max(self.cols, self.rows) < 6 else 3
        d = min((self.width() - 6 + gap) / self.cols, (self.height() - 42 + gap) / self.rows)
        left = (self.width() - self.cols * d + gap) / 2
        for i in range(self.rows):
            for j in range(self.cols):
                yield 10 * (i + 1) + j + 1, C.QRectF(left + d * j, 4 + d * i, d - gap, d - gap)

    def hit(self, p):
        return next((i for i, r in self.rects() if i in IDS and r.contains(p)), None)

    def mousePressEvent(self, e):
        code = self.hit(e.position())
        if code:
            self.selected.emit(code, bool(e.modifiers() & Qt.ShiftModifier))

    def mouseMoveEvent(self, e):
        code = self.hit(e.position())
        self.setCursor(Qt.PointingHandCursor if code else Qt.ArrowCursor)
        if code:
            unit = UNITS[MAPS[self.selected_name]]
            msg = f"Pixel {code}   ·   {self.selected_name}   {readout(self.values[IDS.index(code)])} {unit}\nShift-click adds or removes a pixel."
            self.setToolTip(msg)
        else:
            self.setToolTip("")

    def paintEvent(self, event):
        p = G.QPainter(self)
        p.setRenderHint(G.QPainter.Antialiasing)
        c = self.window().colors
        cols = self.cmap
        f = G.QFont(self.font())
        for code, r in self.rects():
            v = self.values[IDS.index(code)] if code in IDS else math.nan
            if not math.isfinite(v):
                p.setBrush(Qt.NoBrush)
                p.setPen(G.QPen(G.QColor(c["line"]), 1, Qt.DashLine))
                p.drawRoundedRect(r, 3, 3)
                p.setPen(G.QColor(c["sub"]))
                p.drawText(r, Qt.AlignCenter, "–")
                continue
            x = min(1.0, max(0.0, v / self.top)) * (len(cols) - 1)
            i = min(len(cols) - 2, int(x))
            rgb = [
                round(a + (b - a) * (x - i))
                for a, b in zip(cols[i].getRgb()[:3], cols[i + 1].getRgb()[:3])
            ]
            fill = G.QColor(*rgb)
            lum = sum(
                t * (z / 3294.6 if z <= 10 else ((z / 255 + 0.055) / 1.055) ** 2.4)
                for z, t in zip(rgb, (0.2126, 0.7152, 0.0722))
            )
            ink = G.QColor("#101318" if lum > 0.19 else "#ffffff")
            if code in self.chosen:
                p.setBrush(Qt.NoBrush)
                outline = c["fg"] if len(self.chosen) == 1 else c["pens"][self.chosen.index(code)]
                p.setPen(G.QPen(G.QColor(outline), 1.8))
                p.drawRoundedRect(r.adjusted(-1.5, -1.5, 1.5, 1.5), 4, 4)
            p.setPen(Qt.NoPen)
            p.setBrush(fill)
            p.drawRoundedRect(r, 3, 3)
            p.setPen(ink)
            f.setPixelSize(10)
            f.setWeight(G.QFont.Normal)
            p.setFont(f)
            with_id = self.show_ids and r.width() > (37 if self.show_values else 22)
            if with_id:
                p.setOpacity(0.64)
                p.drawText(r.adjusted(5, 4, 0, 0), Qt.AlignLeft | Qt.AlignTop, str(code))
                p.setOpacity(1)
            if self.show_values and r.width() >= 19:
                txt = readout(v, 3 if MAPS[self.selected_name] == 4 else 2)
                f.setPixelSize(max(9, min(28, int(r.width() * 1.46 / max(len(txt), 5)))))
                f.setWeight(G.QFont.Medium)
                p.setFont(f)
                p.drawText(r.adjusted(0, 8 if with_id else 0, 0, 0), Qt.AlignCenter, txt)
        y = int(r.bottom()) + 12
        gradient = G.QLinearGradient(4, 0, self.width() - 4, 0)
        for i, col in enumerate(cols):
            gradient.setColorAt(i / (len(cols) - 1), col)
        p.fillRect(4, y, self.width() - 8, 6, gradient)
        f.setPixelSize(11)
        f.setWeight(G.QFont.Normal)
        p.setFont(f)
        p.setPen(G.QColor(c["sub"]))
        for j in range(5):
            if self.width() < 225 and j % 2:
                continue
            t = f"{self.top * j / 4:g}" + (" " + UNITS[MAPS[self.selected_name]] if j == 4 else "")
            w = p.fontMetrics().horizontalAdvance(t)
            p.drawText(
                int(max(4, min(self.width() - w - 4, 4 + (self.width() - 8) * j / 4 - w / 2))),
                y + 22,
                t,
            )


class Interval(W.QWidget):
    changed = C.Signal(float, float)

    def __init__(self):
        super().__init__()
        self.setFixedHeight(43)
        self.setMinimumWidth(110)
        self.setToolTip("Drag either end to change the visible interval. Drag the middle to move it.")
        self.setMouseTracking(True)
        self.zero = 0
        self.caption = "Buffer"
        self.limits = (0, 1, 0, 1, 1)
        self.drag = None

    def set_range(self, a, b, l, r, t):
        if not self.drag:
            old = self.limits
            self.limits = (a, max(b, a + 0.001), max(a, l), min(b, r), t)
            if old != self.limits:
                self.update()

    def scale(self, t):
        a, b, *_ = self.limits
        return 8 + (self.width() - 16) * (t - a) / (b - a)

    def paintEvent(self, event):
        p = G.QPainter(self)
        c = self.window().colors
        a, b, l, r, t = self.limits
        x, y, z = [int(self.scale(v)) for v in (l, r, t)]
        p.fillRect(8, 10, self.width() - 16, 5, G.QColor(c["line"]))
        p.fillRect(x, 10, y - x, 5, G.QColor(c["sub"]))
        p.fillRect(z - 1, 5, 2, 14, G.QColor(c["accent"]))
        p.setPen(Qt.NoPen)
        p.setBrush(G.QColor(c["fg"]))
        for i in (x, y):
            p.drawRoundedRect(i - 3, 3, 6, 19, 2, 2)
        p.setPen(G.QColor(c["sub"]))
        f = p.font()
        f.setPixelSize(11)
        p.setFont(f)
        rect = C.QRect(6, 24, self.width() - 12, 17)
        p.drawText(rect, Qt.AlignLeft, time_label(a - self.zero))
        p.drawText(rect, Qt.AlignRight, time_label(b - self.zero))
        if self.width() > 225:
            p.drawText(rect, Qt.AlignHCenter, self.caption)

    def mousePressEvent(self, e):
        a, b, l, r, t = self.limits
        x = e.position().x()
        u = self.scale(l)
        v = self.scale(r)
        part = "pan"
        if v - u < 16 and abs(x - (u + v) / 2) < 1.5:
            part = "pan"
        elif min(abs(x - u), abs(x - v)) <= 6:
            part = "start" if abs(x - u) < abs(x - v) else "end"
        elif not u < x < v:
            l = max(a, min(b - (r - l), a + (x - 8) * (b - a) / (self.width() - 16) - (r - l) / 2))
            r = l + self.limits[3] - self.limits[2]
        self.drag = (part, x, l, r)
        self.mouseMoveEvent(e)

    def mouseMoveEvent(self, e):
        a, b, l, r, t = self.limits
        x = e.position().x()
        if not self.drag:
            self.setCursor(
                Qt.SizeHorCursor
                if min(abs(self.scale(v) - x) for v in (l, r)) <= 6
                else Qt.OpenHandCursor
            )
            return
        part, u, l, r = self.drag
        d = (x - u) * (b - a) / (self.width() - 16)
        eps = min(1.0, (b - a) * 0.1)
        if part == "start":
            l = max(a, min(r - eps, l + d))
        elif part == "end":
            r = min(b, max(l + eps, r + d))
        else:
            d = max(a - l, min(b - r, d))
            l += d
            r += d
        self.limits = (a, b, l, r, min(r, max(l, t)))
        self.update()
        self.changed.emit(l, r)

    def mouseReleaseEvent(self, e):
        self.drag = None
