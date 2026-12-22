import csv
import json
from pathlib import Path

import numpy as np
import pytest

from vtpp import _core, client
from vtpp.history import History, export
from vtpp.model import ASSEMBLIES, EXAMPLES, Config, command, duration


def simulate(n=21, assembly="A2M", level=1.0, step=10):
    c = Config(assembly=assembly, cells=n, limit=450)
    d = c.board().receive(0, client.pulse(c.address, level, 3, [22]))
    a = ASSEMBLIES[assembly]
    return _core.Thermal(n, a["volume"], a["area"], step).advance(55000, d[2])


@pytest.mark.parametrize("key", list(ASSEMBLIES))
def test_assembly(key):
    reference = json.loads(Path(__file__).with_name("reference.json").read_text())
    energy, hot, force, t = reference[key]
    # Exercise the thermal model independently of the controller. The
    # reference is an uninterrupted 1 ms, 16 W square input at pixel 22.
    edge = np.zeros((1, 11))
    edge[0, 1], edge[0, 6] = 1000, 16
    data = Config(assembly=key, cells=81).solver().advance(55000, edge)
    assert data[-1, 35] == pytest.approx(energy, abs=2e-6)
    assert data[:, 31].max() == pytest.approx(hot, abs=0.001)
    assert data[:, 34].max() == pytest.approx(force, abs=0.001)
    assert abs(data[data[:, 34].argmax(), 0] - t * 1000) <= 12


@pytest.mark.parametrize("n", [3, 4, 21, 40, 81, 121, 160, 161])
def test_refinement(n):
    fast, reference = simulate(n), simulate(n, step=min(2.5, 2.5 * (81 / n) ** 2))
    assert np.all(np.isfinite(fast))
    assert abs(fast[:, 34].max() - reference[:, 34].max()) < 0.002
    assert abs(fast[:, 31].max() - reference[:, 31].max()) < 0.002


def test_one_continuous_pulse_and_cutoff():
    def center(limit, ms):
        cfg = Config(limit=limit)
        _, result, edges, *_ = cfg.board().receive(0, client.pulse(cfg.address, 1, ms, [22]))
        assert len(edges) == 1 and edges[0, 6] > 0
        return result, edges[0, 1] - edges[0, 0]

    assert center(700, 1) == ("complete", 1000)
    result, t = center(700, 3)
    assert result == "temperature_limit" and 1000 < t < 3000
    assert center(700, 4) == (result, t)
    assert 0 < center(450, 3)[1] < t


def test_pwm_and_train_period_are_independent():
    cfg = Config()
    message = command("/tpp/ta/1/train 2 3 0.05 22 0.25", cfg)
    _, result, edges, _, _, _, requested, completed, _ = cfg.board().receive(0, message)
    assert result == "complete" and requested == completed == 2
    first, second = np.split(edges, 2)
    assert len(first) > 1
    assert np.all(second[:, 0] - first[:, 0] == 60000)
    for cycle in (first, second):
        assert (cycle[:, 1] - cycle[:, 0]).sum() == 750
        assert np.all(np.diff(cycle[:, 0]) == 3000 / len(cycle))


def test_thermal_guard():
    for limit, expected in ((300, "temperature_limit"), (700, "complete")):
        cfg = Config(limit=limit)
        res = cfg.board().receive(0, command(cfg.address + EXAMPLES["Pulse train"], cfg))
        assert res[1] == expected
        assert (res[7] < res[6]) == (expected == "temperature_limit")


def test_protocol():
    cfg = Config()
    b = cfg.board()
    data = command("/tpp/ta/1/train 20 2 0.1 22 0.5 33 0.25", cfg)
    r = b.receive(0, data)
    assert r[1] == "temperature_limit" and 0 < r[7] < 20
    assert b.receive(2000, data)[1] == "busy"
    query = command("/tpp/ta/1/train/status", cfg)
    assert client.unpack(b.receive(3000, query)[0])[2] == [20, 0, "playing"]
    assert client.unpack(b.receive(390000, query)[0])[2] == [20, r[7], "temperature_limit"]
    for bad in [
        b"",
        b"?",
        b"q" * 256,
        b"xyz\0" * 65,
        client.message("/tpp/ta/1", "ffi", np.nan, 1, 22),
        client.message("/tpp/ta/1", "ffii", 1.0, 2.0, 22, 22),
    ]:
        assert not b.receive(400000, bad)[8]
    with pytest.raises(ValueError):
        command("/tpp/ta/1/pattern 2.0 22 1 22 .5", cfg)
    with pytest.raises(ValueError):
        command("/tpp/ta/1/train 32 100 .1 22 .5", cfg)
    with pytest.raises(ValueError):
        duration("0 s")
    with pytest.raises(ValueError):
        Config(cells=162)
    assert duration("1.e3 µs") == 0.001
    assert duration("10. s") == 10.0


def test_export_and_rollover(tmp_path):
    config = Config(buffer=0.040)
    hist = History(config)
    data = simulate()
    hist.add(data[:350], [], config)
    snap = hist.snapshot()
    hist.add(data[349:], [], config)
    assert hist.start == 15000 and snap.end < 55000
    a, b = 51.2, 2311.1
    for kind in ("power", "series", "json"):
        export(snap, a, b, tmp_path / kind, kind)
    with (tmp_path / "power").open() as f:
        energy = sum(
            (float(z["end_us"]) - float(z["start_us"])) * float(z["power_W"]) * 0.001
            for z in csv.DictReader(f)
            if z["pixel"] == "22"
        )
    out = json.loads((tmp_path / "json").read_text())
    assert out["samples"][0][35] == 0 and out["samples"][-1][35] == pytest.approx(energy)
    assert out["interval_us"] == [a, b]
    with (tmp_path / "series").open() as f:
        data = [z for z in csv.DictReader(f) if z["pixel"] == "22"]
    assert float(data[-1]["input_energy_mJ"]) == pytest.approx(energy)
    assert np.min(np.diff(hist.snapshot().slice(15000, 55000)[:, 0])) > 0
    assert snap.slice(40, 40).shape == (1, 64)
    with pytest.raises(ValueError):
        config.solver().advance(10, np.zeros((1, 11)))
