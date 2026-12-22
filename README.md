# Virtual PulseTile

Virtual PulseTile accepts the same pulse commands as the physical array and predicts each pixel’s temperature and blocked force in real time. PulseTile Terminal is a separate desktop app for testing the connection and sending commands.

**[Download Virtual PulseTile](https://github.com/yonvisell/virtual-tpp/releases/latest)** · [API guide (PDF)](https://github.com/yonvisell/virtual-tpp/releases/latest/download/PulseTile-API.pdf) · [OSC interface](https://github.com/yonvisell/virtual-tpp/blob/main/docs/OSC.md) · [Performance](https://github.com/yonvisell/virtual-tpp/blob/main/docs/Performance.md)

![Virtual PulseTile with the simulated pulse train](https://raw.githubusercontent.com/yonvisell/virtual-tpp/main/docs/Virtual-PulseTile.png)

## Pulse timing

`/tpp/ta/1 1.0 3.0 22` requests one continuous full-power pulse on the center pixel for up to 3 ms. The temperature controller can shorten it. Fractional power uses pulse-width modulation within the pulse. A train’s duty cycle sets the time between pulse starts.

Version 1.0.5 changes the power scale. A given command can deliver more energy than in earlier versions. The simulator models the revised R2L controller. Check the firmware version before comparing with a physical array.

## Desktop apps

The full download includes **Virtual PulseTile** and **PulseTile Terminal**. Choose the terminal-only download if you already have a simulator or controller. Both apps run locally without an account or a separate Python installation.

Extract the archive and open each app from its folder. On macOS, choose arm64 for Apple silicon or x86_64 for Intel. On Windows and Linux, keep the libraries next to the executable. Mac builds are not notarized and Windows builds are unsigned.

## Check the connection

Open both apps. Leave the address and port at `127.0.0.1` and `5054` for a local test. Click **Check connection** in PulseTile Terminal. A reply confirms communication. Press Enter to send the prefilled pulse to pixel 22. In the simulator, **Last command** shows the response.

Click **API** next to **Command** for syntax, field definitions and examples. Each download includes a printable copy in **PulseTile-API.pdf**.

![PulseTile Terminal](docs/Terminal.png)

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

R2L controller source revision c1b06b2. The guide describes the four-strand assumptions, nominal assemblies, thermal integration, energy and peak definitions. See NOTICE.md for dependencies.

Yon Visell · UCSB
