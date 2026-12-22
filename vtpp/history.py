"""Immutable blocks share storage between the rolling buffer and paused views."""

import csv
import json
from collections import deque
from dataclasses import asdict, dataclass
from pathlib import Path
from threading import Lock

import numpy as np

from .model import ASSEMBLIES, FIELDS, IDS


def at(rows, t):
    """Interpolate thermal state and retain piecewise constant switching power."""
    i = int(np.searchsorted(rows[:, 0], t, side="right")) - 1
    if i < 0:
        return rows[0].copy()
    if i == len(rows) - 1 or rows[i, 0] == t:
        return rows[i].copy()
    a, b = rows[i : i + 2]
    out = a + (b - a) * ((t - a[0]) / (b[0] - a[0]))
    out[1::7] = a[1::7]
    out[0] = t
    return out


@dataclass(frozen=True)
class Snapshot:
    blocks: tuple
    events: tuple
    start: float
    end: float
    config: object

    def slice(self, left, right):
        left = max(self.start, left)
        right = min(self.end, right)
        if right < left:
            raise ValueError("No samples in this interval.")
        # Neighbor rows allow exact interpolation across block boundaries.
        parts = []
        for block in reversed(self.blocks):
            if block[0, 0] > right:
                parts = [block[:1]]
                continue
            parts.append(block)
            if block[0, 0] <= left:
                break
        rows = np.concatenate(parts[::-1])
        lo = rows[:, 0].searchsorted(left, side="right")
        hi = rows[:, 0].searchsorted(right, side="left")
        ends = [at(rows, right)] if right > left else []
        data = np.vstack([at(rows, left), rows[lo:hi], *ends])
        data[:, 7::7] -= data[0, 7::7].copy()
        return data


class History:
    # 512 MB watchdog for long acquisitions. Unused capacity is never allocated.
    def __init__(self, config, capacity=512 * 1024**2):
        self.lock = Lock()
        self.blocks = deque()
        self.events = deque()
        self.capacity = capacity
        self.bytes = 0
        self.truncated = False
        self.end = self.start = 0.0
        self.config = config

    def add(self, rows, events, cfg):
        with self.lock:
            self.config = cfg
            if self.blocks:
                # A command may start at the previous endpoint. The new
                # right-continuous sample then owns that instant.
                last = self.blocks.pop()
                self.bytes -= last.nbytes
                if len(last) > 1:
                    self.blocks.append(last[:-1])
                    self.bytes += last[:-1].nbytes
            self.blocks.append(rows)
            self.bytes += rows.nbytes
            self.events.extend(events)
            self.end = float(rows[-1, 0])
            cutoff = max(0.0, self.end - cfg.buffer * 1e6)
            while len(self.blocks) > 1 and (
                self.blocks[1][0, 0] <= cutoff or self.bytes > self.capacity
            ):
                self.bytes -= self.blocks.popleft().nbytes
            self.start = max(cutoff, self.blocks[0][0, 0])
            self.truncated = self.start > cutoff + 0.01
            while self.events and self.events[0]["end_us"] < self.start:
                self.events.popleft()

    def snapshot(self, span=None):
        with self.lock:
            start = self.start if span is None else max(self.start, self.end - span)
            parts = []
            for b in reversed(self.blocks):
                parts.append(b)
                if b[0, 0] <= start:
                    break
            return Snapshot(
                tuple(reversed(parts)),
                tuple(ev for ev in self.events if ev["start_us"] <= self.end),
                start,
                self.end,
                self.config,
            )


def export(snapshot, left, right, path, kind):
    """Write a consistent snapshot. CSV switching rows use half-open intervals."""
    data = snapshot.slice(left, right)
    a, b = data[0, 0], data[-1, 0]
    path = Path(path)
    partial = path.with_name(path.name + ".partial")
    try:
        with partial.open("w", encoding="utf-8", newline="") as f:
            if kind == "json":
                cfg = snapshot.config
                events = []
                for ev in snapshot.events:
                    if ev["start_us"] <= b and ev["end_us"] >= a:
                        if ev["end_us"] > b:
                            ev = dict(ev, end_us=None, result="in progress", completed=None)
                        events.append(ev)
                meta = dict(
                    source="Virtual PulseTile 1.0.5 · simulation",
                    controller="4a23a85",
                    settings=asdict(cfg),
                    assembly=ASSEMBLIES[cfg.assembly],
                    rail_V=5.8,
                    wire_count=4,
                    ambient_C=25.0,
                    interval_us=[float(a), float(b)],
                    commands=events,
                    pixels=IDS,
                    fields=FIELDS,
                    columns=["elapsed_us"] + [f"{p}_{key}" for p in IDS for key in FIELDS],
                    peaks=[
                        dict(
                            pixel=p,
                            force_mN=float(data[:, 6 + i * 7].max()),
                            time_force_us=float(data[data[:, 6 + i * 7].argmax(), 0]),
                            temperature_C=float(data[:, 3 + i * 7].max()),
                            time_temperature_us=float(data[data[:, 3 + i * 7].argmax(), 0]),
                        )
                        for i, p in enumerate(IDS)
                    ],
                )
                f.write(json.dumps(meta, ensure_ascii=False)[:-1] + ',"samples":[')
                for i in range(0, len(data), 500):
                    if i:
                        f.write(",")
                    f.write(json.dumps(data[i : i + 500].tolist(), separators=(",", ":"))[1:-1])
                f.write("]}")
            elif kind == "power":
                writer = csv.writer(f)
                writer.writerow(("pixel", "start_us", "end_us", "power_W"))
                for j, p in enumerate(IDS):
                    P = data[:, 1 + 7 * j]
                    change = np.r_[0, np.where(np.diff(P) != 0)[0] + 1, len(data) - 1]
                    for u, v in zip(change, change[1:]):
                        if P[u] and u < v:
                            writer.writerow((p, data[u, 0], data[v, 0], P[u]))
            else:
                writer = csv.writer(f)
                writer.writerow(("pixel", "elapsed_ms", *FIELDS))
                for j, p in enumerate(IDS):
                    writer.writerows((p, r[0] * 0.001, *r[1 + j * 7 : 8 + j * 7]) for r in data)
        partial.replace(path)
    except BaseException:
        partial.unlink(missing_ok=True)
        raise
