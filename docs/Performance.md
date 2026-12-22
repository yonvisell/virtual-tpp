# Virtual PulseTile performance on Apple M2 Pro

## Live display in 1.0.1

The two-second scrolling window refreshed at 30.3 Hz with 21 cells and 30.1 Hz with 161 cells. In two five-second tests the simulator completed all 250 commands and answered all 250 status queries. The 95th percentile sample ages were 14.0 and 17.9 ms respectively. The original app was also displaying a separate five-second live window on the same machine. [Measurements](live-clock.json) used the nine-pixel workload below with `--cells 21 161 --seconds 5`.

## Original 1.0.0 measurements with a 60 ms live window

The 21-cell model computed 11.4 seconds of array response per wall-clock second. All tested meshes maintained real time during the localhost test, including 161 cells per pixel. The display refreshed approximately 30 times per second. These are measurements of the simulator on one computer.

| Cells per span | Computation × real time | GUI updates/s | 95th percentile sample age, ms | 95th percentile status reply, ms | Commands completed |
|---:|---:|---:|---:|---:|---:|
| 3 | 26.38 | 30.1 | 8.14 | 4.36 | 100/100 |
| 11 | 17.02 | 30.1 | 7.82 | 4.91 | 100/100 |
| 21 | 11.44 | 30.4 | 7.87 | 4.35 | 100/100 |
| 41 | 6.88 | 30.4 | 7.05 | 5.12 | 100/100 |
| 61 | 4.96 | 30.2 | 7.79 | 4.65 | 100/100 |
| 81 | 3.84 | 28.8 | 7.92 | 6.75 | 100/100 |
| 121 | 2.69 | 29.6 | 8.02 | 4.88 | 100/100 |
| 161 | 2.09 | 30.1 | 9.89 | 4.86 | 100/100 |

A separate 30 s test at 161 cells completed all 750 commands and answered all 750 queries. The interface updated at 30.08 Hz. The 95th percentile age was 10.89 ms and the maximum was 12.58 ms. [Longer test results](extended.json).

## Conditions

Apple M2 Pro, macOS, Python 3.12.16, PySide6 Essentials 6.9.3, PyQtGraph 0.14.0, NumPy 2.2.6. Four equal wires per pixel, A2M assembly, 5.8 V, 700 °C limit, interleaved mode. At 25 commands/s each pattern requested all nine pixels in row order for 1.5 ms per pixel at level 0.35. This gives a scheduled duration of 13.5 ms per 40 ms period.

The computation column is the median of three independent one-second simulations without wall-clock waits. It includes command parsing, control, the electrical solve, thermal integration and conversion to sampled arrays. A value of one indicates that calculation alone takes the whole available time.

Each live test used four seconds of real UDP traffic with the full Qt application drawing the four default plots and map using the offscreen Qt platform. Each drive message was followed by a status query. The measured age is the model clock minus the time of the last displayed sample when a Qt update finishes. It excludes subsequent screen scanout and the wait for the next refresh. A status round trip includes the local client socket and a reply, and cannot establish drive delivery on hardware. Completion counts come from internal command events. The tests do not imply a hard scheduling guarantee on general-purpose operating systems.

## Accuracy and reproduction

The solver exploits mirror symmetry of a wire with equal contact temperatures. A maximum step of 10 µs keeps the axial diffusion number at or below 0.121 throughout the supported range. At each electrical edge the integrator takes a shortened step. In the 3 ms full-level center pulse, the 161-cell calculation agreed with the 0.633 µs reference to 0.002 mN and 0.002 °C. At 21 cells the peak force is about 0.71% higher than at 161 cells for that case. Increasing cell count reduces spatial discretization error. It cannot address uncertain heat transfer or gas leakage.

Use `python -m vtpp.benchmark --output results.json` from a development install. For the same offscreen mode set the environment variable `QT_QPA_PLATFORM` to `offscreen`. The optional `--compute-only` flag omits the Qt and network tests. [Raw results](benchmark.json) include worst observed age, frame intervals, rejected messages and reply counts.
