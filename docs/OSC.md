# PulseTile OSC interface

[Two-page API guide (PDF)](https://github.com/yonvisell/virtual-tpp/releases/latest/download/PulseTile-API.pdf) · In Virtual PulseTile, click **API** next to **Command** for the same field reference.

Virtual PulseTile listens for Open Sound Control (OSC) over UDP at 127.0.0.1 port 5054 by default. The virtual board has one positive integer array ID. The examples use array 1.

## Driving

In the default **interleave** mode, duration T applies to each nonzero pixel in the order sent. A command for N such pixels takes approximately N × T. Zero levels take no time. One OSC message schedules the entire sequence.

For example, `/tpp/ta/1 1.0 3.0 22` applies full supply voltage to pixel 22 for one uninterrupted pulse of up to 3 ms. The controller shortens the pulse if the estimated mean wire temperature reaches its target. This stops the remaining sequence. A current or measurement fault can also end delivery.

| Address | Arguments in order |
|---|---|
| `/tpp/ta/1` | Power level, pulse duration in ms, then one or more pixel IDs |
| `/tpp/ta/1/pattern` | Pulse duration in ms, then a pixel ID and power level for each pixel |
| `/tpp/ta/1/train` | Pulse count, duration in ms, duty cycle, then a pixel ID and power level for each pixel |

The client sends the command once and continues immediately. The board controls pulse timing, electrical current and wire temperature locally. It sends no drive reply and discards drive commands received while a pulse, pattern or train is playing. It continues to answer status requests and accept configuration changes. Each new setting takes effect on the next drive command.

IDs give row and column, each counted from 1. ID 22 is the center pixel. Each ID may appear once per command. Encode IDs and pulse count as OSC int32. Encode duration, power level, temperature limit and duty cycle as OSC float32. Send a single OSC message per UDP packet, up to 256 bytes.

| Parameter | Accepted values |
|---|---|
| Power level | 0.0–1.0 per pixel. Level 1.0 is continuous drive. A fractional level sets the fraction of each PWM cycle spent ON. |
| Pulse duration | 1–100 ms per pixel |
| Pulse count | 1–32, with a maximum train duration of 2 s |
| Duty cycle | 0.05–1.0. Requested period between pulses of the same pixel = T / duty cycle. It cannot be shorter than one complete pass through the pixels. No gap follows the last pass. |

```text
/tpp/ta/1 0.5 1.0 22
/tpp/ta/1/pattern 2.0 22 0.5 33 0.25
/tpp/ta/1/train 20 2.0 0.1 22 0.5 33 0.25
```

The train example requests 2 ms on pixel 22 at 50% power followed by 2 ms on pixel 33 at 25% power. It requests a new pair every 20 ms. The nominal duration is 384 ms. In general, the nominal period is max(T / duty, N × T). Switching and measurement setup take additional time when the pulses are back to back. The receiver declines nominal schedules over 2 s.

Power controls pulse-width modulation (PWM) within a pulse. For example, `/tpp/ta/1/train 20 3.0 0.05 22 0.25` requests 20 pulses, 60 ms apart, with 50 µs ON and 150 µs OFF during each 3 ms pulse. The timer uses whole microseconds. At low power the controller can use fewer PWM cycles to fit the electrical measurement. The minimum ON time is 8 µs. When the first ON time is at least 40 µs the controller samples during that ON time. Shorter pulses use the calibrated model without a fresh resistance reading.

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

Synchronous mode uses a common enable signal for up to three current-admissible pixels. All nonzero levels must match. Use interleaved mode for different levels. The controller estimates individual powers in a simultaneous group from the electrical model and the shared current measurement.

The board sends one reply to the IP address and port of the requesting client and continues immediately. Status fields in order are state (`disabled`, `ready` or `playing`), calibrated (0/1), fault (0/1), wire count, most recent J1 voltage in V, configured NiCr limit in °C, and configured mode. Their OSC types are `,siiiffs`. The last two fields describe the settings for the next command. Status is optional.

`/tpp/ta/1/train/status` queries the last train processed by this array. It returns `requested`, `completed` and `result` (OSC `,iis`). One completed repetition means every nonzero pixel finished its requested pulse duration. A stopped repetition can have delivered partial energy. Results include `idle`, `playing`, `complete`, `below_resolution`, `current_limit`, `temperature_limit`, `timing_limit` and fault reasons. A later train replaces the record. A dropped or overlapping packet leaves the previous record intact. This optional query cannot confirm delivery of a particular UDP packet.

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