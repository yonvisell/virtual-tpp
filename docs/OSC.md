# PulseTile OSC interface

[Two-page API guide (PDF)](https://github.com/yonvisell/virtual-tpp/releases/latest/download/PulseTile-API.pdf) · In Virtual PulseTile, click **API** next to **Command** for the same field reference.

Virtual PulseTile listens for Open Sound Control (OSC) over UDP at 127.0.0.1 port 5054 by default. The virtual board has one positive integer array ID. The examples use array 1.

## Driving

In the default **interleave** mode, duration T applies to each nonzero pixel in the order sent. A command for N such pixels takes approximately N × T. Zero levels take no time. One OSC message schedules the entire sequence.

For example, `/tpp/ta/1 1.0 1.0 11 12 13 21 22 23` requests six successive 1 ms pulses. Each pixel gets a 4.36 mJ target. The driver switches the supply on and off to deliver this energy within each pixel’s pulse. Once the energy target is met, the driver stays off until the next turn. Current, temperature and timing limits can stop a sequence early.

| Address | Arguments in order |
|---|---|
| `/tpp/ta/1` | Power level, pulse duration in ms, then one or more pixel IDs |
| `/tpp/ta/1/pattern` | Pulse duration in ms, then a pixel ID and power level for each pixel |
| `/tpp/ta/1/train` | Pulse count, duration in ms, duty cycle, then a pixel ID and power level for each pixel |

The client sends the command once and continues immediately. The board controls pulse timing, electrical current and wire temperature locally. It sends no drive reply and discards drive commands received while a pulse, pattern or train is playing. It continues to answer status requests and accept configuration changes. Each new setting takes effect on the next drive command.

IDs give row and column, each counted from 1. ID 22 is the center pixel. Each ID may appear once per command. Encode IDs and pulse count as OSC int32. Encode duration, power level, temperature limit and duty cycle as OSC float32. Send a single OSC message per UDP packet, up to 256 bytes.

| Parameter | Accepted values |
|---|---|
| Power level | 0.0–1.0 per pixel. Level 1.0 requests 4.36 W mean NiCr power during the requested pulse. |
| Pulse duration | 1–100 ms per pixel |
| Pulse count | 1–32, with a maximum train duration of 2 s |
| Duty cycle | 0.05–1.0. Requested period between pulses of the same pixel = T / duty cycle. It cannot be shorter than one complete pass through the pixels. No gap follows the last pass. |

```text
/tpp/ta/1 0.5 1.0 22
/tpp/ta/1/pattern 2.0 22 0.5 33 0.25
/tpp/ta/1/train 20 2.0 0.1 22 0.5 33 0.25
```

In interleave mode the train repeats a pair of 2 ms pulses twenty times. Pixel 22 runs at half level from 0–2 ms and pixel 33 at quarter level from 2–4 ms. Both are off for the next 16 ms. The pair repeats every 20 ms for a total scheduled span of 384 ms. In general, the period is max(T / duty, N × T). If the adjusted train exceeds 2 s the receiver declines it before heating.

Each nonzero pixel of a repeated train must have enough requested energy for an isolated resistance measurement in each pulse. The board charges that measurement to the requested energy. At 5.8 V with four nominal wires, the minimum budget for a measurement is about 1.00 mJ (level 0.23 at 1 ms). At 6.0 V the minimum rises to about 1.075 mJ. At 6.3 V it reaches 1.185 mJ, so a 1 ms quarter-level train is declined before the first edge. The minimum depends on measured rail voltage and calibrated wire resistance. Individual commands retain the limited unmeasured energy allowance.

## Model temperatures

Send `/tpp/ta/1/temperature` with no arguments (OSC type tag `,`). The reply uses the same address and nine float32 values in °C (`,fffffffff`), in order **11, 12, 13, 21, 22, 23, 31, 32, 33**. One UDP datagram goes each way. No configuration or status request is needed.

Each value estimates the mean temperature of the wire suspended over that pixel's opening. The model cannot resolve the hottest point along the wire. The board evaluates cooling to one common time on copies of the nine model states. This query neither heats the wires nor samples the converter. It produces no reply until a calibrated model is available. During playback the board services queries between powered intervals. Polling consumes processor time, so keep it out of the drive command sequence.

## Configuration and optional diagnostics

| Request | Reply |
|---|---|
| `/tpp/ta/1/config "synchronous"` | `/tpp/ta/1/config "configured"` |
| `/tpp/ta/1/config "interleave"` | `/tpp/ta/1/config "configured"` |
| `/tpp/ta/1/config/limit 450.0` | `/tpp/ta/1/config/limit "configured"` |
| `/tpp/ta/1/status` | For example, `/tpp/ta/1/status "playing" 1 0 4 5.8 450.0 "interleave"` |
| `/tpp/ta/1/train/status` | For example, `/tpp/ta/1/train/status 10 10 "complete"` |

Virtual PulseTile starts in **interleave** mode at 700 °C (the physical controller defaults to 450 °C) and accepts up to nine pixels. The temperature limit ranges from 100 to 750 °C. An invalid argument at a recognized configuration address returns the string `invalid`.

Synchronous mode schedules up to three pixels together over the same T. The controller checks the requested group before the first powered measurement. If a triple finishes one pixel early, the remaining pair will draw from a less heavily loaded supply. The board checks all three possible pairs in advance. If any exceeds the predicted current limits, it skips the entire pulse without heating. In either mode a limit encountered after heating starts can interrupt delivery.

The board sends one reply to the IP address and port of the requesting client and continues immediately. Status fields in order are state (`disabled`, `ready` or `playing`), calibrated (0/1), fault (0/1), wire count, most recent J1 voltage in V, configured NiCr limit in °C, and configured mode. Their OSC types are `,siiiffs`. The last two fields describe the settings for the next command. Status is optional.

`/tpp/ta/1/train/status` queries the last train processed by this array. It returns `requested`, `completed` and `result` (OSC `,iis`). One completed repetition means every nonzero pixel finished its pulse within the controller’s energy resolution. A stopped repetition can have delivered partial energy. Results include `idle`, `playing`, `complete`, `probe_required`, `below_resolution`, `current_limit`, `temperature_limit`, `timing_limit` and fault reasons. A later train replaces the record. A dropped or overlapping packet leaves the previous record intact. This optional query cannot confirm delivery of a particular UDP packet.

## Optional Python example

```python
from client import Client

display = Client("127.0.0.1", unit=1)
try:
    display.train(20, 2.0, 0.1, {22: 0.5, 33: 0.25})
finally:
    display.close()
```

The example client uses the Python standard library to send binary OSC. Any OSC sender can drive the array. `command(level, ms, pixels)`, `pattern(ms, levels)` and `train(count, on_ms, duty, levels)` return None after sending. Only `temperatures()`, `set_mode(name)`, `set_limit(degC)`, `status()` and `train_status()` wait for a reply (default timeout 0.5 s). Network or validation errors raise exceptions.

With Virtual PulseTile open, use `python client.py 127.0.0.1 --status` from the extracted release folder. In a source checkout substitute `python -m vtpp.client`.