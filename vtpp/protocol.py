"""Text to OSC for the simulator and the independent terminal."""

from . import client


def encode(text, address):
    """Encode one command using the same types as the R2L client."""
    words = text.strip().split()
    if not words:
        raise ValueError("Enter an OSC address followed by arguments.")
    path, *args = words
    if path in ["/train", "/pattern"]:
        path = address + path
    if not path.startswith(address):
        raise ValueError("Use array address " + address)
    suffix = path[len(address) :]
    if suffix in ("/status", "/temperature", "/train/status") and not args:
        return client.message(path, "")
    if suffix == "/config" and len(args) == 1 and args[0].strip('"') in client.MODES:
        return client.message(path, "s", args[0].strip('"'))
    if suffix == "/config/limit" and len(args) == 1 and 100 <= float(args[0]) <= 750:
        return client.message(path, "f", float(args[0]))
    if suffix == "" and len(args) >= 3:
        return client.pulse(path, float(args[0]), float(args[1]), list(map(int, args[2:])))
    k = {"/train": 3, "/pattern": 1}.get(suffix)
    if not k or len(args) <= k or (len(args) - k) % 2:
        raise ValueError("Check the command address and the number of arguments.")
    levels = {int(p): float(v) for p, v in zip(args[k::2], args[k + 1 :: 2])}
    if len(levels) * 2 != len(args) - k:
        raise ValueError("Specify each pixel once.")
    if k == 1:
        return client.pattern(address, float(args[0]), levels)
    return client.train(address, int(args[0]), float(args[1]), float(args[2]), levels)
