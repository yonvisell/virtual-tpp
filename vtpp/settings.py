import math

from PySide6 import QtWidgets as W

from .model import ASSEMBLIES, SIGNALS, UNITS, Config, duration, duration_text, number, readout
from .widgets import COLORS, Qt, box, button, combo, label, separator


class Settings(W.QDialog):
    def __init__(self, win):
        super().__init__(win)
        self.setWindowTitle("Settings   ·   Virtual PulseTile")
        self.resize(843, 504)
        cfg = win.engine.config
        self.owner = win
        self.colors = win.colors
        main = box(self, pad=19, gap=13)
        grid = W.QGridLayout()
        grid.setHorizontalSpacing(16)
        grid.setVerticalSpacing(9)
        main.addLayout(grid)
        for k, title in enumerate(["Controller", "Thermal model", "Array layout"]):
            grid.addWidget(label(title, "strong"), 0, k * 2, 1, 2)

        def add(title, r, c, widget, tip):
            grid.addWidget(label(title, "", tip), r, 2 * c)
            grid.addWidget(widget, r, 2 * c + 1)
            widget.setToolTip(tip)
            widget.setAccessibleName(title)
            return widget

        def integer(v, a, b):
            x = W.QSpinBox()
            x.setRange(a, b)
            x.setValue(v)
            return x

        self.limit = add(
            "Temperature target (°C)",
            1,
            0,
            W.QLineEdit(number(cfg.limit)),
            "Target for the controller’s estimated mean wire temperature (100–750 °C). Applies to the next command.",
        )
        self.limit.setObjectName("temperature")
        self.mode = add(
            "Drive",
            2,
            0,
            combo(["Interleaved", "Synchronous"], ""),
            "Interleaving gives each pixel the stated duration. Synchronous drive accepts up to three pixels at the same level.",
        )
        self.mode.setCurrentIndex(int(cfg.mode == "synchronous"))
        self.unit = add("Array ID", 3, 0, integer(cfg.unit, 1, 2147483647), "OSC address /tpp/ta/<ID>.")
        self.cells = add(
            "Cells per span",
            1,
            1,
            integer(cfg.cells, 3, 161),
            "Number of equal axial segments for the exposed 2.9 mm of wire.",
        )
        self.assembly = combo([f"{k} · {v['name']}" for k, v in ASSEMBLIES.items()], "")
        self.assembly.setMinimumWidth(247)
        self.assembly.setSizeAdjustPolicy(W.QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.assembly.setCurrentIndex(list(ASSEMBLIES).index(cfg.assembly))
        grid.addWidget(self.assembly, 2, 2, 1, 2)
        self.assembly.setAccessibleName("Assembly")
        self.details = label("", "sub")
        self.details.setWordWrap(True)
        grid.addWidget(self.details, 3, 2, 2, 2)
        self.rows = add(
            "Rows",
            1,
            2,
            integer(cfg.rows, 1, 9),
            "View a subset of the array or inspect an extended layout. Missing pixels have dashes.",
        )
        self.cols = add(
            "Columns", 2, 2, integer(cfg.cols, 1, 9), "The electrical model provides nine pixels."
        )
        self.pitch = add(
            "Pitch (mm)",
            3,
            2,
            W.QLineEdit(number(cfg.pitch)),
            "Physical spacing between centers for the layout preview.",
        )
        self.layout_note = label("", "sub")
        grid.addWidget(self.layout_note, 4, 4, 1, 2)
        grid.addWidget(label("4 wires   ·   5.8 V   ·   25 °C", "sub"), 4, 0, 1, 2)
        for w in (self.cells, self.rows, self.cols, self.unit):
            w.setMaximumWidth(117)
            w.valueChanged.connect(self.describe)
        for w in (self.limit, self.pitch):
            w.setMaximumWidth(108)
        self.assembly.currentIndexChanged.connect(self.describe)
        self.pitch.textChanged.connect(self.describe)
        self.history = box(None, True)
        main.addLayout(self.history)
        self.buffer = W.QLineEdit(duration_text(cfg.buffer))
        self.buffer.setAccessibleName("Buffer duration")
        self.buffer.setMaximumWidth(100)
        self.slider = W.QSlider(Qt.Horizontal)
        self.slider.setAccessibleName("Logarithmic buffer duration")
        self.slider.setToolTip("Logarithmic scale. Type any positive duration to extend the scale.")
        self.buffer.setToolTip(
            "Time to keep. Bare numbers are seconds. Memory is allocated as samples arrive."
        )
        self.lo = label("", "sub")
        self.hi = label("", "sub")
        for w in [label("Buffer duration"), self.buffer, self.lo, self.slider, self.hi]:
            self.history.addWidget(w)
        self.slider.valueChanged.connect(self.move_slider)
        self.buffer.textChanged.connect(self.sync)
        self.sync()
        main.addWidget(separator())
        main.addWidget(label("Plots", "strong"))
        self.signals = []
        check = W.QGridLayout()
        check.setHorizontalSpacing(14)
        check.setVerticalSpacing(11)
        main.addLayout(check)
        for i, title in enumerate((*SIGNALS, "Peak force")):
            x = W.QCheckBox(title + " (" + (UNITS[i] if i < 7 else "mN") + ")")
            x.setChecked(i in win.signals if i < 7 else win.peak_marker)
            check.addWidget(x, i // 3, i % 3)
            self.signals.append(x)
        self.signals[7].setToolTip("Mark the maximum on the blocked force trace.")
        self.signals[7].toggled.connect(lambda on: on and self.signals[5].setChecked(True))
        self.signals[5].toggled.connect(lambda on: on or self.signals[7].setChecked(False))
        self.grid = W.QCheckBox("Plot grid")
        self.grid.setChecked(win.grid)
        check.addWidget(self.grid, 2, 2)
        row = box(None, True, gap=10)
        main.addLayout(row)
        self.cmap = combo(COLORS, "Map colors")
        self.cmap.setCurrentText(win.cmap)
        self.theme = combo(["White", "Black"], "Background")
        self.theme.setCurrentIndex(int(win.dark))
        self.ids = W.QCheckBox("Pixel numbers")
        self.ids.setChecked(win.map.show_ids)
        self.values = W.QCheckBox("Values")
        self.values.setChecked(win.map.show_values)
        for w in (label("Colormap"), self.cmap, self.ids, self.values, label("Background"), self.theme):
            row.addWidget(w)
        self.info = label("", "sub")
        self.info.setWordWrap(True)
        main.addWidget(self.info)
        row = box(None, True)
        row.addStretch()
        row.addWidget(button("Cancel", "Discard changes", self.reject))
        self.apply_btn = button("Apply", "Apply settings", self.apply)
        self.apply_btn.setObjectName("primary")
        self.apply_btn.setDefault(True)
        row.addWidget(self.apply_btn)
        main.addLayout(row)
        self.describe()

    def sync(self):
        try:
            v = duration(self.buffer.text(), "s")
        except ValueError:
            return
        self.slider.blockSignals(True)
        a = min(-300, math.floor(math.log10(v) * 100))
        b = max(300, math.ceil(math.log10(v) * 100))
        self.slider.setRange(a, b)
        self.slider.setValue(round(math.log10(v) * 100))
        self.slider.blockSignals(False)
        self.lo.setText(duration_text(10 ** (a / 100)))
        self.hi.setText(duration_text(10 ** (b / 100)))

    def move_slider(self, t):
        self.buffer.blockSignals(True)
        self.buffer.setText(duration_text(float(f"{10 ** (t / 100):.3g}")))
        self.buffer.blockSignals(False)

    def describe(self):
        if not hasattr(self, "info"):
            return
        self.key = list(ASSEMBLIES)[self.assembly.currentIndex()]
        a = ASSEMBLIES[self.key]
        self.assembly.setToolTip(a["name"] + " · " + a["note"])
        self.details.setText(
            f"{readout(a['volume'])} mm³  ·  {readout(a['area'])} mm²\n{readout(2900 / self.cells.value())} µm per cell"
        )
        cfg = self.owner.engine.config
        try:
            p = float(self.pitch.text())
            self.layout_note.setText(
                f"{p * (self.cols.value() - 1):g} × {p * (self.rows.value() - 1):g} mm center span"
            )
        except ValueError:
            self.layout_note.setText("")
        new = (cfg.assembly, cfg.cells, cfg.unit) != (self.key, self.cells.value(), self.unit.value())
        self.info.setText(
            "Changing the assembly, mesh or array ID starts a cold model and clears the current history. Export it first to keep it."
            if new
            else "Layout changes affect the map. The electrical model retains the nine original pixel addresses."
        )

    def apply(self):
        try:
            cfg = Config(
                self.key,
                self.cells.value(),
                float(self.limit.text()),
                ["interleave", "synchronous"][self.mode.currentIndex()],
                self.unit.value(),
                duration(self.buffer.text(), "s"),
                self.rows.value(),
                self.cols.value(),
                float(self.pitch.text()),
            )
            self.owner.configure(self, cfg)
        except (ValueError, RuntimeError, OverflowError) as exc:
            self.info.setText(str(exc))
            return
        self.accept()
