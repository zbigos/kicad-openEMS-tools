"""A checksum of the model of a group, to tell whether a finished simulation still holds after the board has changed.

It is taken from what openEMS would be given: every mesh line, box, via, material and load, recorded while build.py makes
the model. So it changes when a result could change, whether through the board, the config or this program, and only then.
Copper of other nets, other parts of the board and the names of files are not in the model, and not in here either.
"""
import hashlib
from dataclasses import replace
from typing import Any

import numpy as np

from .build import Model, assemble
from .nets import Driver

DIGITS = 8                           # of every number. More would tell apart what only rounding made different


class Recorder:
    """Stands in for the objects of openEMS: takes any call, and writes it down."""

    def __init__(self, name: str, lines: list[str]) -> None:
        self._name, self._lines = name, lines

    def __getattr__(self, name: str) -> "Recorder":
        if name.startswith("__"):
            raise AttributeError(name)
        return Recorder(f"{self._name}.{name}", self._lines)

    def __getitem__(self, index: int) -> "Recorder":
        return Recorder(f"{self._name}[{index}]", self._lines)

    def __call__(self, *args: Any, **kwargs: Any) -> "Recorder":
        given = [_text(value) for value in args] + [f"{key}={_text(value)}" for key, value in sorted(kwargs.items())]
        call = f"{self._name}({', '.join(given)})"
        self._lines.append(call)
        return Recorder(call, self._lines)

    def __str__(self) -> str:
        return self._name


def fingerprint(model: Model, drivers: list[Driver]) -> str:
    """The same for the same model, in whatever order the board file has its tracks and vias."""
    lines = [f"port {number} {port.name} {port.net}" for number, port in enumerate(model.ports)]
    lines += [f"driver {driver.name}" for driver in drivers]
    # Recording the field changes no voltage, so runs stay valid if that is turned on or off.
    model = replace(model, config=replace(model.config, fields=False))
    assemble(model, drivers, Recorder("csx", lines), Recorder("fdtd", lines))
    return hashlib.sha256("\n".join(sorted(lines)).encode()).hexdigest()


def _text(value: Any) -> str:
    if isinstance(value, (list, tuple, np.ndarray)):
        return f"[{' '.join(_text(item) for item in value)}]"
    if isinstance(value, (float, np.floating)):
        return f"{value + 0.0:.{DIGITS}g}"
    return str(value)
