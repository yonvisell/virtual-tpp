"""Reproduce nine-pixel throughput and localhost timing with the actual GUI."""

import argparse
import json
import platform
import threading
import time
from pathlib import Path

import numpy as np

from .model import IDS, Config, client


def inputs(cfg):
    return client.pattern(cfg.address, 1.5, {p: 0.35 for p in IDS})


def throughput(cfg, seconds):
    board = cfg.board()
    solver = cfg.solver()
    drive = inputs(cfg)
    completed = 0
    periods = max(1, round(seconds * 25))
    t0 = time.perf_counter()
    for k in range(periods):
        data = board.receive(k * 40000, drive)
        solver.advance((k + 1) * 40000, data[2])
        completed += data[1] == "complete"
    elapsed = time.perf_counter() - t0
    return dict(
        cells=cfg.cells, speed=round(0.04 * periods / elapsed, 3), completed=completed, requests=periods
    )


def measure_gui(cfg, seconds, app):
    from PySide6 import QtCore as C

    from .app import Window

    win = Window(port=0, cfg=cfg, demo=False)
    win.show()
    app.processEvents()
    e = win.engine
    drive = inputs(cfg)
    samples = []
    times = []
    latency = []
    errors = []
    count = round(seconds * 25)
    c = client.Client("127.0.0.1", port=e.address[1], timeout=2)

    def send():
        t0 = time.perf_counter()
        try:
            for i in range(count):
                time.sleep(max(0, t0 + i * 0.04 - time.perf_counter()))
                c.socket.sendto(drive, c.address)
                start = time.perf_counter()
                c.status()
                latency.append((time.perf_counter() - start) * 1000)
        except Exception as exc:
            errors.append(str(exc))

    def frame():
        if win.shown:
            times.append(time.perf_counter())
            samples.append((e.elapsed() - win.shown.end) / 1000)

    sender = threading.Thread(target=send)
    loop = C.QEventLoop()
    win.timer.timeout.connect(frame)
    try:
        sender.start()
        C.QTimer.singleShot(round(seconds * 1000), loop.quit)
        loop.exec()
        sender.join(timeout=3)
        time.sleep(0.075)
        snap = e.history.snapshot()
        if e.error or errors or len(times) < 3:
            raise RuntimeError(e.error or str(errors))
        return dict(
            sent=count,
            accepted=e.accepted,
            completed_live=sum(ev["result"] == "complete" for ev in snap.events),
            busy=e.busy,
            invalid=e.invalid,
            replies=len(latency),
            fps=round((len(times) - 1) / (times[-1] - times[0]), 2),
            age95_ms=round(float(np.percentile(samples, 95)), 3),
            age_max_ms=round(max(samples), 3),
            frame95_ms=round(float(np.percentile(np.diff(times), 95) * 1000), 3),
            status95_ms=round(float(np.percentile(latency, 95)), 3),
        )
    finally:
        c.close()
        win.close()
        win.deleteLater()
        app.processEvents()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--cells", type=int, nargs="+", default=[3, 11, 21, 41, 61, 81, 121, 161])
    parser.add_argument("--seconds", type=float, default=4)
    parser.add_argument("--compute-only", action="store_true")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if not 0.5 <= args.seconds <= 120:
        parser.error("Use 0.5–120 seconds per timing trial.")
    if not args.compute_only:
        from PySide6.QtWidgets import QApplication

        app = QApplication([])
        app.setQuitOnLastWindowClosed(False)
        app.setStyle("Fusion")
    report = dict(
        machine=platform.platform(), python=platform.python_version(), seconds=args.seconds, results=[]
    )
    for n in args.cells:
        cfg = Config(cells=n, buffer=max(10.0, args.seconds + 1))
        through = [throughput(cfg, 1.0) for _ in range(3)]
        row = sorted(through, key=lambda r: r["speed"])[1]
        if not args.compute_only:
            row.update(measure_gui(cfg, args.seconds, app))
        print(json.dumps(row), flush=True)
        report["results"].append(row)
        if args.output:
            args.output.write_text(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
