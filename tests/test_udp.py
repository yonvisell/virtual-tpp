import socket
import time

import pytest

from vtpp import client
from vtpp.model import Config
from vtpp.receiver import Engine


def test_loopback():
    e = Engine(port=0)
    c = client.Client(e.address[0], port=e.address[1], timeout=2)
    try:
        assert c.status()["limit_C"] == 700
        assert c.set_limit(580.25) == "configured"
        with pytest.raises(ValueError):
            c.set_limit(900)
        assert c._query("/config/limit", "f", 900.0, reply_tags="s") == ["invalid"]
        assert c.status()["limit_C"] == 580.25
        c.train(25, 2, 0.1, {22: 0.05, 33: 0.05})
        time.sleep(0.02)
        assert c.status()["state"] == "playing"
        assert c.train_status()["result"] == "playing"
        assert max(c.temperatures()) > 25
        c.command(0.25, 2, [11])
        assert c.set_mode("synchronous") == "configured"
        assert c.status()["mode"] == "synchronous"
        time.sleep(0.53)
        assert c.train_status()["completed"] == 25
        assert e.busy == 1
        c.socket.sendto(b"bad", e.address)
        c.socket.sendto(b"_" * 300, e.address)
        c.command(0.3, 2, [11, 12, 13, 21])
        time.sleep(0.04)
        assert e.invalid >= 4
        assert e.history.end > 500000 and not e.error
        c.command(0.25, 1, [11])
        time.sleep(0.04)
        assert e.accepted == 2
        e.configure(Config(buffer=0.015, cells=3))
        time.sleep(0.06)
        snap = e.history.snapshot()
        assert snap.end - snap.start == 15000
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as used:
            used.bind(("127.0.0.1", 0))
            with pytest.raises(OSError):
                e.rebind(*used.getsockname())
        assert c.status()["state"] == "ready"
        e.rebind(None, 0)
        assert e.address is None
        addr = e.rebind("127.0.0.1", 0)
        assert addr[1] > 0
    finally:
        c.close()
        e.close()
    assert not e.listener.is_alive() and not e.solver.is_alive()
