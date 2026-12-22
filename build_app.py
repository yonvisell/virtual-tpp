"""Build and verify a portable application bundle for the current system."""

import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

from PySide6.QtGui import QImage, QPainter
from PySide6.QtSvg import QSvgRenderer

root = Path(__file__).resolve().parent
os.chdir(root)
out = root / "dist"
out.mkdir(exist_ok=True)
icon = root / "build" / "device.png"
icon.parent.mkdir(exist_ok=True)
image = QImage(512, 512, QImage.Format_ARGB32)
image.fill(0)
paint = QPainter(image)
from PySide6.QtCore import QRectF

QSvgRenderer("vtpp/data/device.svg").render(paint, QRectF(12, 77, 488, 358))
paint.end()
image.save(str(icon))
name = "Virtual PulseTile"
darwin = sys.platform == "darwin"
win = sys.platform == "win32"
args = [
    sys.executable,
    "-m",
    "PyInstaller",
    "--noconfirm",
    "--clean",
    "--windowed",
    "--name",
    name,
    "--collect-data",
    "vtpp",
    "--hidden-import",
    "PySide6.QtSvg",
    "--exclude-module",
    "matplotlib",
    "--exclude-module",
    "scipy",
    "--exclude-module",
    "OpenGL",
    "--exclude-module",
    "tkinter",
    "--icon",
    str(icon),
]
if darwin:
    args += ["--osx-bundle-identifier", "edu.ucsb.virtualtpp"]
subprocess.run(args + ["launch.py"], check=True)
folder = out / (name + ".app" if darwin else name)
exe = folder / "Contents/MacOS" / name if darwin else folder / (name + ".exe" if win else name)
env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
subprocess.run([str(exe), "--smoke-test"], env=env, check=True, timeout=80)
osname = "macOS" if darwin else "Windows" if win else "Linux"
arch = "arm64" if platform.machine().lower() in ("arm64", "aarch64") else "x86_64"
base = f"Virtual-PulseTile-{osname}-{arch}"
stage = out / base
if stage.exists():
    shutil.rmtree(stage)
stage.mkdir()
for item in [
    "README.md",
    "NOTICE.md",
    "vtpp/client.py",
    "vtpp/data/guide.html",
    "docs/OSC.md",
    "docs/PulseTile-API.pdf",
]:
    shutil.copy2(item, stage)
shutil.copytree("licenses", stage / "licenses")
from importlib.metadata import distribution

for pkg in ("numpy", "pyqtgraph", "pillow", "pyinstaller", "pybind11", "colorama", "packaging"):
    dist = distribution(pkg)
    for item in dist.files or ():
        if item.name.lower().startswith(("license", "copying", "notice")) and (
            ".dist-info" in str(item) or ".libs" in str(item)
        ):
            dest = stage / "licenses" / pkg / str(item).split(".dist-info/")[-1]
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(dist.locate_file(item), dest)
shutil.move(str(folder), stage / folder.name)
# A separate lightweight Qt process accepts commands without loading the
# simulation, binding a receiver, or importing NumPy and PyQtGraph.
terminal_name = "PulseTile Terminal"
terminal_args = [
    sys.executable,
    "-m",
    "PyInstaller",
    "--noconfirm",
    "--windowed",
    "--name",
    terminal_name,
    "--icon",
    str(icon),
    "--exclude-module",
    "numpy",
    "--exclude-module",
    "pyqtgraph",
    "--exclude-module",
    "tkinter",
    "--exclude-module",
    "PIL",
]
if darwin:
    terminal_args += ["--osx-bundle-identifier", "edu.ucsb.tppterminal"]
subprocess.run(terminal_args + ["launch_terminal.py"], check=True)
terminal_folder = out / (terminal_name + ".app" if darwin else terminal_name)
terminal_exe = (
    terminal_folder / "Contents/MacOS" / terminal_name
    if darwin
    else terminal_folder / (terminal_name + ".exe" if win else terminal_name)
)
subprocess.run([str(terminal_exe), "--smoke-test"], env=env, check=True, timeout=60)


def archive(directory):
    if darwin:
        subprocess.run(
            ["ditto", "-c", "-k", "--keepParent", str(directory), str(directory) + ".zip"],
            check=True,
        )
    else:
        shutil.make_archive(str(directory), "zip" if win else "gztar", out, directory.name)
    print("Verified", directory.name)


# Use the identical executable for the standalone and combined downloads.
standalone = out / f"PulseTile-Terminal-{osname}-{arch}"
if standalone.exists():
    shutil.rmtree(standalone)
standalone.mkdir()
for item in ("NOTICE.md", "OSC.md", "PulseTile-API.pdf"):
    shutil.copy2(stage / item, standalone)
shutil.copytree(stage / "licenses", standalone / "licenses")
shutil.move(str(terminal_folder), standalone / terminal_folder.name)
if darwin:
    for bundle in (standalone / terminal_folder.name, stage / folder.name):
        subprocess.run(["codesign", "--verify", "--deep", "--strict", str(bundle)], check=True)
archive(standalone)
if darwin:
    subprocess.run(
        ["ditto", str(standalone / terminal_folder.name), str(stage / terminal_folder.name)], check=True
    )
else:
    shutil.copytree(standalone / terminal_folder.name, stage / terminal_folder.name)
archive(stage)
