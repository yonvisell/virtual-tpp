# Virtual PulseTile

A desktop simulator for the R2L thermopneumatic pixel array. Send OSC commands over UDP, inspect the thermal response and compare predicted blocked forces. Written in Python with PySide6 and PyQtGraph. A C++ extension implements the electrical and thermal calculations and uses the R2L firmware scheduler.

**[Download Virtual PulseTile](https://github.com/yonvisell/virtual-tpp/releases/latest)** · [OSC interface](https://github.com/yonvisell/virtual-tpp/blob/main/docs/OSC.md) · [Performance](https://github.com/yonvisell/virtual-tpp/blob/main/docs/Performance.md)

![Virtual PulseTile with the simulated pulse train](https://raw.githubusercontent.com/yonvisell/virtual-tpp/main/docs/Virtual-PulseTile.png)

## Open the app

Download the archive for your operating system and extract the entire folder. Python and a compiler are unnecessary for the bundled app. The bundled programs are distributed without a commercial signing certificate or Apple notarization. Use the source installation below if your system restricts unverified applications.

- **macOS** — choose arm64 for Apple silicon or x86_64 for Intel. Open Virtual PulseTile.app.
- **Windows** — extract the x86_64 ZIP and open Virtual PulseTile.exe inside the Virtual PulseTile folder. Keep the adjacent _internal directory.
- **Linux** — extract the x86_64 tar.gz on a desktop with Qt system libraries. Open the Virtual PulseTile executable in its folder. The build uses Ubuntu 22.04.

Start with **Center pulse**. Press Enter in Command or click ↵. Click a pixel and Shift-click others to compare their traces. Click either peak readout to inspect the corresponding time. Play animates the pixel map. **Live** follows arriving samples. **Last command** recalls a short response that has scrolled off screen. The **?** button opens the complete guide and methods in a separate window. A copy is included as guide.html.

The opening example uses an independent cold simulation. The model starts at 25 °C. The controller defaults to a 700 °C temperature limit, four wires per pixel, a 5.8 V supply, interleaving and 21 cells per exposed span. These are simulation parameters. The app only drives a numerical model. It does not qualify a physical device.

## Confirm reception with TPP Terminal

1. Open Virtual PulseTile and check for the green **Listening** dot. Only one receiver can use the same local address and port. A red ring indicates a closed socket.
2. Click **Terminal** or launch **TPP Terminal** separately. The standalone application uses 127.0.0.1 port 5054 initially. Press Enter to send the prefilled command `/tpp/ta/1 1.0 3.0 22` over UDP.
3. Click **Last command** within the buffer interval to inspect the pulse. **Resume live** returns to scrolling. New commands leave a held snapshot intact. **Array only** hides the plots and **Expand** restores them.
4. Enter `/tpp/ta/1/status` in the terminal. A reply confirms that a controller answered. Drive commands have no acknowledgement. Use ↑ and ↓ to recall commands.

![TPP Terminal](docs/Terminal.png) ![Compact view](docs/Array.png)

## Send from Max

Open **Virtual PulseTile.maxpat** in the Max examples folder. Lock the patch and click either message. The first drives pixel 22 for 3 ms. The second sends 20 pulses spaced 60 ms apart. The [direct patch](examples/Max/Virtual%20PulseTile.maxpat) uses Max’s built-in `udpsend 127.0.0.1 5054`. The [CNMAT example](examples/Max/Virtual%20PulseTile%20CNMAT.maxpat) sets OpenSoundControl to single-message mode when it opens. Virtual PulseTile and the R2L controller expect one typed OSC message per datagram.

**Live** scrolls from −2 s to zero by default. Select **Live** again to hold the display. **Listening** switches UDP reception on or off. The simulation clock and cooling continue in either case. Use **Last command** to see the latest response with its onset at zero. Exports keep the original model times and precision.

## Try a local sender

The receiver listens on 127.0.0.1 port 5054 by default. For the optional Python client use the included client.py with Python 3.11 or later. It needs only the standard library.

```sh
python client.py 127.0.0.1 --status
python client.py 127.0.0.1 --level 0.6 --ms 3 --pixels 22
python client.py 127.0.0.1 --train 10 --ms 2 --duty 0.1 --pixels 22 33 --levels 0.5 0.25
python client.py 127.0.0.1 --train-status
```

The local editor and UDP receiver share controller and thermal state. Overlapping drive commands are discarded. Status and configuration remain available. Choose a specific local interface only on a trusted network. The receiver has no authentication. A held view does not suspend reception.

## Build from source

Use 64-bit Python 3.12 and a C++17 compiler (Xcode command line tools, Visual Studio C++ Build Tools or g++). In the source directory create a virtual environment and activate it. On Windows use `.venv\Scripts\activate` for Command Prompt.

```sh
python -m venv .venv
source .venv/bin/activate
python -m pip install .
virtual-tpp
```

For development install with `python -m pip install -e .` instead. Then use `python -m vtpp.app` and `python -m vtpp.client 127.0.0.1 --status`. To build a standalone archive, install the tools in requirements-build.txt in a clean environment, install the project in editable mode, then execute `python build_app.py`. The build starts the packaged application and tests it through localhost.

```sh
python -m pytest -q
python -m vtpp.benchmark
```

R2L controller source revision 4a23a85. The guide describes the four-strand assumptions, nominal assemblies, thermal integration, energy and peak definitions. See NOTICE.md for dependencies.

Yon Visell · UCSB
