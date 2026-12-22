"""Interface between the command editor, firmware and sampled thermal state."""

import json
import math
import re
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from . import _core, client
from .protocol import encode

DATA = Path(__file__).parent / "data"
ASSEMBLIES = json.loads((DATA / "assemblies.json").read_text(encoding="utf-8"))
IDS = (11, 12, 13, 21, 22, 23, 31, 32, 33)
SIGNALS = (
    "Electrical power",
    "Mean wire temperature",
    "Peak temperature",
    "Gas temperature",
    "Pressure",
    "Blocked force",
    "Input energy",
)
UNITS = ("W", "°C", "°C", "°C", "kPa", "mN", "mJ")
FIELDS = (
    "power_W",
    "mean_wire_C",
    "peak_wire_C",
    "gas_C",
    "pressure_kPa",
    "blocked_force_mN",
    "input_energy_mJ",
)
MAPS = {
    "Blocked force": 5,
    "Peak force": 5,
    "Mean wire temperature": 1,
    "Peak temperature": 2,
    "Local wire maximum": 2,
    "Gas temperature": 3,
    "Pressure": 4,
    "Electrical power": 0,
    "Input energy": 6,
}
EXAMPLES = {
    "Pulse train": "/train 3 1.5 0.1 11 0.09 12 0.17 13 0.12 21 0.21 22 0.32 23 0.25 31 0.11 32 0.22 33 0.14",
    "Column sweep": "/pattern 1.5 11 0.2 21 0.52 31 0.27 12 0.68 22 1.0 32 0.76 13 0.33 23 0.91 33 0.47",
    "Center pulse": " 1.0 3.0 22",
    "Four repetitions": "/train 4 1.5 0.1 11 0.08 12 0.11 13 0.08 21 0.11 22 0.25 23 0.11 31 0.08 32 0.11 33 0.08",
}
EMPTY = np.empty((0, 11))


@dataclass(frozen=True)
class Config:
    assembly: str = "A2M"
    cells: int = 21
    limit: float = 700.0
    mode: str = "interleave"
    unit: int = 1
    buffer: float = 10.0
    rows: int = 3
    cols: int = 3
    pitch: float = 4.2

    def __post_init__(self):
        if self.mode not in client.MODES or self.assembly not in ASSEMBLIES:
            raise ValueError("Unknown mode or assembly")
        if not 3 <= self.cells <= 161:
            raise ValueError("Choose 3 to 161 cells.")
        if not 100 <= self.limit <= 750:
            raise ValueError("Temperature limit must be between 100 and 750 °C.")
        if not 1 <= self.unit <= 2147483647:
            raise ValueError("Use a positive 32-bit array ID.")
        if not 1 <= self.rows <= 9 or not 1 <= self.cols <= 9:
            raise ValueError("Use 1–9 rows and columns.")
        if not all(math.isfinite(x) and x > 0 for x in [self.pitch, self.buffer]):
            raise ValueError("Enter positive values for pitch and buffer.")

    @property
    def address(self):
        return f"/tpp/ta/{self.unit}"

    def solver(self):
        a = ASSEMBLIES[self.assembly]
        return _core.Thermal(self.cells, a["volume"], a["area"])

    def board(self):
        return _core.Board(self.unit, self.limit, self.mode == "synchronous")


def command(text, config):
    return encode(text, config.address)


def duration(s, default="ms"):
    m = re.fullmatch(
        r"\s*([+]?(?:\d+\.?\d*|\.\d+)(?:e[+-]?\d+)?)\s*(us|µs|μs|ms|s|min|h)?\s*", s.lower()
    )
    if m:
        value = (
            float(m[1])
            * {"us": 1e-6, "µs": 1e-6, "μs": 1e-6, "ms": 0.001, "s": 1.0, "min": 60.0, "h": 3600.0}[
                m[2] or default
            ]
        )
        if math.isfinite(value) and value > 0:
            return value
    raise ValueError("Enter a positive duration such as 500 µs, 25 ms or 10. s.")


def number(v):
    txt = f"{v:.8g}"
    return txt + "." if "." not in txt and "e" not in txt else txt


def duration_text(seconds):
    if seconds < 0.001:
        return number(seconds * 1.0e6) + " µs"
    if seconds < 1:
        return number(seconds * 1.0e3) + " ms"
    return number(seconds) + " s"


def readout(v, places=2):
    """Up to three significant digits with a floor for residual model noise."""
    if abs(v) < 0.5 * 10**-places:
        return "0"
    digits = min(places, 2 - math.floor(math.log10(abs(v))))
    text = f"{round(float(v), digits):.{max(0, digits)}f}"
    return text.rstrip("0").rstrip(".") if "." in text else text


def time_label(us):
    if abs(us) < 0.0005:
        return "0 s"
    scale, unit = (1, "µs") if abs(us) < 1000 else (1000, "ms") if abs(us) < 1e6 else (1e6, "s")
    return f"{readout(us / scale, 3)} {unit}"
