import sys

from pybind11.setup_helpers import Pybind11Extension
from setuptools import setup

setup(
    ext_modules=[
        Pybind11Extension(
            "vtpp._core",
            ["native/engine.cpp"],
            depends=["native/control.h", "native/osc.h", "native/plant.h", "native/thermal.h"],
            cxx_std=17,
            extra_compile_args=["/O2", "/fp:precise"]
            if sys.platform == "win32"
            else ["-O3", "-ffp-contract=off"],
        )
    ]
)
