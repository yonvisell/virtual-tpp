"""A wall-clock OSC endpoint and a separate numerical worker, independent of Qt."""

import dataclasses
import errno
import queue
import select
import socket
import threading
import time

from .history import History
from .model import EMPTY, Config, client


def bind(host, port):
    host = host.strip().removeprefix("udp://").rstrip("/")
    if not host or not (0 <= port <= 65535):
        raise ValueError("Enter an IPv4 address and UDP port.")
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.bind((host, port))
        sock.setblocking(False)
        return sock
    except OSError as exc:
        sock.close()
        if exc.errno == errno.EADDRINUSE or getattr(exc, "winerror", None) == 10048:
            raise OSError(
                f"UDP port {port} is in use. Choose a different port or stop the other listener."
            ) from exc
        raise
    except Exception:
        sock.close()
        raise


def describe(data):
    path, tags, args = client.unpack(data)
    return " ".join([path, *[f"{u:.7g}" if isinstance(u, float) else str(u) for u in args]])


class Engine:
    def __init__(self, cfg=Config(), host="127.0.0.1", port=5054):
        self.sock = None
        self.address = None
        self.problem = ""
        try:
            self.sock = bind(host, port)
            self.address = self.sock.getsockname()
        except (ValueError, OSError) as exc:
            self.problem = str(exc)
        self.config = cfg
        self.history = History(cfg)
        # Use the high-resolution timer for sub-millisecond packet timestamps on Windows.
        self.origin = time.perf_counter_ns()
        self.board = cfg.board()
        self.work = queue.SimpleQueue()
        self.control = queue.SimpleQueue()
        self.wake, self.signal = socket.socketpair()
        self.stopping = threading.Event()
        self.received = self.busy = self.invalid = self.accepted = 0
        self.last_rx = -1.0e12
        self.last_command = None
        self.last_reply = ""
        self.error = ""
        self.rejection = ""
        self.max_lag = 0
        self.solver = threading.Thread(
            target=self._safe, args=(self._integrate,), name="Axial wire model", daemon=True
        )
        self.listener = threading.Thread(
            target=self._safe, args=(self._listen,), name="TPP UDP", daemon=True
        )
        self.solver.start()
        self.listener.start()

    def _safe(self, func):
        try:
            func()
        except Exception as exc:
            import traceback

            self.error = str(exc)
            traceback.print_exc()
            self.stopping.set()

    def elapsed(self):
        return (time.perf_counter_ns() - self.origin) // 1000

    def _action(self, *args):
        if self.stopping.is_set():
            raise RuntimeError(self.error or "Receiver stopped.")
        reply = queue.Queue()
        self.control.put((args, reply))
        self.signal.send(b"x")
        try:
            value = reply.get(timeout=2)
        except queue.Empty:
            raise RuntimeError(self.error or "Receiver did not respond.")
        if isinstance(value, Exception):
            raise value
        return value

    def submit(self, data):
        return self._action("packet", data)

    def rebind(self, host, port):
        return self._action("bind", host, port)

    def configure(self, cfg):
        return self._action("configure", cfg)

    def close(self):
        self.stopping.set()
        self.work.put(None)
        try:
            self.signal.send(b"x")
        except OSError:
            pass
        self.listener.join(3)
        self.solver.join(3)
        for sock in (self.sock, self.signal, self.wake):
            if sock:
                sock.close()

    def _packet(self, data, origin):
        now = self.elapsed()
        reply, result, edges, until, limit, mode, n, count, drove = self.board.receive(now, data)
        if origin == "udp":
            self.received += 1
            self.last_rx = now
        event = None
        if drove:
            self.accepted += 1
            txt = describe(data)
            train = "/train " in txt
            event = dict(
                start_us=now,
                end_us=until,
                origin=origin,
                command=txt,
                result=result,
                requested=n if train else 1,
                completed=count if train else int(result == "complete"),
                limit_C=limit,
                mode=mode,
            )
            self.last_command = event
        elif result == "configured":
            self.config = dataclasses.replace(self.config, limit=limit, mode=mode)
            event = dict(
                start_us=now,
                end_us=now,
                origin=origin,
                command=describe(data),
                result=result,
                limit_C=limit,
                mode=mode,
            )
        elif result == "busy":
            self.busy += 1
        elif result != "query":
            self.rejection = (
                "OSC bundle rejected. Send one message per packet. In Max, connect directly to udpsend."
                if data.startswith(b"#bundle\0")
                else "Command rejected. Check the OSC address, argument types and limits."
            )
            self.invalid += 1
        if event is not None:
            self.work.put((now, edges, [event], self.config))
        return reply, result, event

    def _manage(self, args):
        op, *rest = args
        if op == "packet":
            return self._packet(rest[0], "editor")
        if op == "bind":
            host, port = rest
            if self.address == (host, port):
                return self.address
            new = bind(host, port) if host is not None else None
            if self.sock:
                self.sock.close()
            self.sock = new
            self.address = new.getsockname() if new else None
            self.problem = ""
            return self.address
        cfg = rest[0]
        if (cfg.assembly, cfg.cells, cfg.unit) != (
            self.config.assembly,
            self.config.cells,
            self.config.unit,
        ):
            if self.elapsed() < self.board_end:
                raise ValueError("Wait for the current command to finish before changing the model.")
            self.board = cfg.board()
            self.origin = time.perf_counter_ns()
            self.history = History(cfg)
            self.last_command = None
            self.last_rx = -1.0e12
            self.work.put((self.history, cfg))

        else:
            if cfg.limit != self.config.limit:
                self._packet(client.message(cfg.address + "/config/limit", "f", cfg.limit), "settings")
            if cfg.mode != self.config.mode:
                self._packet(client.message(cfg.address + "/config", "s", cfg.mode), "settings")
        self.config = cfg
        self.work.put((self.elapsed(), EMPTY, [], cfg))
        return self.config

    @property
    def board_end(self):
        return self.last_command["end_us"] if self.last_command else 0

    def _listen(self):
        while not self.stopping.is_set():
            ready, _, _ = select.select([self.wake] + ([self.sock] if self.sock else []), [], [], 0.003)
            if self.stopping.is_set():
                break
            if self.sock in ready:
                for _ in range(64):
                    try:
                        data, peer = self.sock.recvfrom(65535)
                    except (BlockingIOError, ConnectionResetError):
                        break
                    reply, _, _ = self._packet(data, "udp")
                    if reply:
                        try:
                            self.sock.sendto(reply, peer)
                        except OSError:
                            pass
            if self.wake in ready:
                self.wake.recv(1)
                if self.stopping.is_set():
                    break
                args, ack = self.control.get()
                try:
                    result = self._manage(args)
                except Exception as exc:
                    result = exc
                ack.put(result)
            self.work.put((self.elapsed(), EMPTY, [], self.config))

    def _integrate(self):
        cfg = self.config
        solver = cfg.solver()
        history = self.history
        self._ready = True
        while not self.stopping.is_set():
            task = self.work.get()
            if task is None:
                return
            if len(task) == 2:
                history, cfg = task
                solver = cfg.solver()
                continue
            target, edges, events, cfg = task
            if target == solver.time and not events:
                continue
            while target > solver.time + 20000:
                if self.stopping.is_set():
                    return
                rows = solver.advance(solver.time + 20000, EMPTY)
                history.add(rows, [], history.config)
            rows = solver.advance(target, edges)
            history.add(rows, events, cfg)
            self.max_lag = max(self.max_lag, self.elapsed() - target)
