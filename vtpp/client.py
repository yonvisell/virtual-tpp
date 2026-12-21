"""Configure the tactile array and send pulses over OSC/UDP."""

import argparse
import json
import math
import socket
import struct

FULL_SCALE_W = 4.36
MODES = ("synchronous", "interleave")


def string(value):
    raw = value.encode("ascii") + b"\0"
    return raw + b"\0" * ((-len(raw)) % 4)


def message(path, tags, *values):
    if len(tags) != len(values):
        raise ValueError("OSC type count")
    data = string(path) + string("," + tags)
    for typ, value in zip(tags, values):
        data += string(value) if typ == "s" else struct.pack(">" + typ, value)
    return data


def unpack(data):
    def take_string(offset):
        end = data.index(0, offset)
        following = (end + 4) & ~3
        if following > len(data) or any(data[end:following]):
            raise ValueError("OSC string padding")
        return data[offset:end].decode("ascii"), following

    path, k = take_string(0)
    tags, k = take_string(k)
    if not tags.startswith(","):
        raise ValueError("OSC type tags")
    result = []
    for typ in tags[1:]:
        if typ == "s":
            value, k = take_string(k)
        elif typ in ("i", "f"):
            (value,) = struct.unpack_from(">" + typ, data, k)
            k += 4
        else:
            raise ValueError("OSC type")
        result.append(value)
    if k != len(data):
        raise ValueError("trailing OSC data")
    return path, tags, result


def pixel_code(cell):
    if isinstance(cell, int) and not isinstance(cell, bool):
        row, col = divmod(cell, 10)
    elif isinstance(cell, (tuple, list)) and len(cell) == 2:
        row, col = cell
    else:
        raise ValueError("use (row,column) or decimal 11..33")
    if type(row) is not int or type(col) is not int or row not in (1, 2, 3) or col not in (1, 2, 3):
        raise ValueError("pixel outside 3 by 3 array")
    return 10 * row + col


def pulse(path, level, ms, pixels):
    ids = [pixel_code(k) for k in pixels]
    if not 1 <= len(ids) <= 9 or len(set(ids)) != len(ids):
        raise ValueError("select one to nine distinct pixels")
    if not (math.isfinite(level) and math.isfinite(ms) and 0 <= level <= 1 and 1 <= ms <= 100):
        raise ValueError("level 0..1; duration 1..100 ms")
    return message(path, "ff" + "i" * len(ids), level, ms, *ids)


def pattern(path, ms, levels):
    if not 1 <= len(levels) <= 9 or not math.isfinite(ms) or not 1 <= ms <= 100:
        raise ValueError("select one to nine pixels and 1..100 ms")
    values = [ms]
    ids = set()
    for pixel, level in levels.items():
        code = pixel_code(pixel)
        if code in ids or not math.isfinite(level) or not 0 <= level <= 1:
            raise ValueError("duplicate pixel or invalid level")
        ids.add(code)
        values.extend((code, level))
    return message(path + "/pattern", "f" + "if" * len(ids), *values)


def train(path, count, on_ms, duty, levels):
    if (
        type(count) is not int
        or not 1 <= count <= 32
        or not math.isfinite(duty)
        or not 0.05 <= duty <= 1
    ):
        raise ValueError("use 1–32 repetitions and duty fraction 0.05–1")
    # Check the minimum span. Only the board knows the active mode and pass duration.
    _, _, args = unpack(pattern(path, on_ms, levels))
    duty = struct.unpack(">f", struct.pack(">f", duty))[0]
    on_us = math.floor(args[0] * 1000 + 0.5)
    period_us = math.floor(on_us / duty + 0.5)
    elapsed = (count - 1) * period_us + on_us
    if elapsed > 2_000_000:
        raise ValueError("train schedule exceeds two seconds")
    return message(path + "/train", "iff" + "if" * len(levels), count, args[0], duty, *args[1:])


class Client:
    def __init__(self, host, unit=1, port=5054, timeout=0.5):
        if type(unit) is not int or not 1 <= unit <= 2**31 - 1:
            raise ValueError("array ID must be a positive int32")
        self.path = f"/tpp/ta/{unit}"
        self.address = (socket.gethostbyname(host), port)
        self.socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.timeout = timeout

    def close(self):
        self.socket.close()

    def command(self, level, ms, pixels):
        self.socket.sendto(pulse(self.path, level, ms, pixels), self.address)

    def pattern(self, ms, levels):
        self.socket.sendto(pattern(self.path, ms, levels), self.address)

    def train(self, count, on_ms, duty, levels):
        self.socket.sendto(train(self.path, count, on_ms, duty, levels), self.address)

    def _query(self, suffix, tags, *values, reply_tags):
        # Each query has its own return port, so a late reply cannot satisfy a later call.
        path = self.path + suffix
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as conn:
            conn.connect(self.address)
            conn.settimeout(self.timeout)
            conn.send(message(path, tags, *values))
            address, types, args = unpack(conn.recv(256))
        if address != path or types != "," + reply_tags:
            raise ValueError("unexpected OSC reply")
        return args

    def temperatures(self):
        """Nine modeled free-span means in °C, in row order from 11 to 33."""
        return self._query("/temperature", "", reply_tags="fffffffff")

    def status(self):
        args = self._query("/status", "", reply_tags="siiiffs")
        state, calibrated, fault, wires, rail, limit, mode = args
        return dict(
            state=state,
            calibrated=bool(calibrated),
            fault=bool(fault),
            wires=wires,
            rail_V=rail,
            limit_C=limit,
            mode=mode,
        )

    def train_status(self):
        """Last train processed by this array, including a train in progress."""
        requested, completed, result = self._query("/train/status", "", reply_tags="iis")
        return dict(requested=requested, completed=completed, result=result)

    def set_mode(self, mode):
        if mode not in MODES:
            raise ValueError("use synchronous or interleave")
        return self._query("/config", "s", mode, reply_tags="s")[0]

    def set_limit(self, limit_C):
        if not math.isfinite(limit_C) or not 100 <= limit_C <= 750:
            raise ValueError("temperature limit must be 100–750 °C")
        return self._query("/config/limit", "f", limit_C, reply_tags="s")[0]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("host")
    parser.add_argument("--unit", type=int, default=1)
    parser.add_argument("--port", type=int, default=5054)
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--status", action="store_true")
    action.add_argument(
        "--train-status", action="store_true", help="query the last train processed by the array"
    )
    action.add_argument("--mode", choices=MODES)
    action.add_argument("--limit", type=float)
    action.add_argument("--train", type=int, metavar="COUNT")
    parser.add_argument("--pixels", nargs="+", type=int)
    level = parser.add_mutually_exclusive_group()
    level.add_argument("--level", type=float)
    level.add_argument("--levels", nargs="+", type=float)
    parser.add_argument("--ms", type=float)
    parser.add_argument("--duty", type=float)
    a = parser.parse_args()
    config = a.mode is not None or a.limit is not None or a.status or a.train_status
    if config and any(v is not None for v in (a.pixels, a.levels, a.level, a.ms, a.duty)):
        parser.error("drive arguments require a pulse, pattern, or train")
    if (a.train is None) != (a.duty is None):
        parser.error("use --train with --duty")
    cli = Client(a.host, a.unit, a.port)
    try:
        if a.status or a.train_status:
            print(json.dumps(cli.train_status() if a.train_status else cli.status(), indent=2))
        elif a.mode is not None:
            print(cli.set_mode(a.mode))
        elif a.limit is not None:
            print(cli.set_limit(a.limit))
        else:
            if not a.pixels or a.ms is None:
                parser.error("specify --pixels and --ms")
            levels = (
                a.levels
                if a.levels is not None
                else [0.5 if a.level is None else a.level] * len(a.pixels)
            )
            if len(levels) != len(a.pixels) or len(set(a.pixels)) != len(a.pixels):
                parser.error("give each pixel once and one level per pixel")
            if a.train is not None:
                cli.train(a.train, a.ms, a.duty, dict(zip(a.pixels, levels)))
            elif a.levels is not None:
                cli.pattern(a.ms, dict(zip(a.pixels, levels)))
            else:
                cli.command(levels[0], a.ms, a.pixels)
    finally:
        cli.close()


if __name__ == "__main__":
    main()
