"""Read a finished run and answer simple questions about it."""
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
from numpy.typing import NDArray

from ..simulate.jobs import read_probe

Array = NDArray[np.float64]


@dataclass
class Run:
    info: dict[str, Any]             # run.json
    time: Array                      # seconds
    voltage: dict[str, Array]        # {port name: volts}
    source: Array                    # the pulse behind the driving resistor

    def dc_gain(self, port: str) -> float:
        """Settled voltage at a port for a 1 V step at the source: the ratio of the areas under both pulses."""
        return _area(self.voltage[port], self.time) / _area(self.source, self.time)

    def expected_dc(self) -> float:
        """What the driven net should settle at: a divider of the driving resistor and all others in parallel."""
        driver = next(port for port in self.info["ports"] if port["excite"] == 1)
        others = sum(1 / port["ohm"] for port in self.info["ports"]
                     if port["net"] == driver["net"] and port is not driver)
        return float(1 / (1 + driver["ohm"] * others))

    def problems(self) -> list[str]:
        """Signs that the model or the simulated time is wrong. Empty for a healthy run."""
        out = []
        driver = next(port for port in self.info["ports"] if port["excite"] == 1)
        for port in self.info["ports"]:
            if port["net"] == driver["net"] and abs(self.dc_gain(port["name"]) - self.expected_dc()) > 0.05:
                out.append(f"{port['name']} settles at {self.dc_gain(port['name']):.2f} instead of {self.expected_dc():.2f}: "
                           "the net is shorted, broken or missing copper in the model")
        if self.tail() > 1e-3:
            out.append(f"{self.tail():.1%} of the pulse is still ringing at the end: raise pulse.time_ns")
        return out

    def peak(self, port: str) -> float:
        """Largest voltage at a port, relative to the largest at the source."""
        return float(np.abs(self.voltage[port]).max() / np.abs(self.source).max())

    def tail(self) -> float:
        """What is left at the end, relative to the peak. Should be tiny, or the simulated time is too short."""
        last = self.time > 0.95 * self.time[-1]
        return max(float(np.abs(v[last]).max()) for v in self.voltage.values()) / float(np.abs(self.source).max())


def _area(values: Array, time: Array) -> float:
    return float(((values[1:] + values[:-1]) / 2 * np.diff(time)).sum())


def load(folder: str | Path) -> Run:
    folder = Path(folder)
    info = json.loads((folder / "run.json").read_text())
    voltage, source, time = {}, None, None
    for port in info["ports"]:
        rows = read_probe(folder / f"port_ut_{port['number']}")
        time = rows[:, 0]
        voltage[port["name"]] = rows[:, 1]
        if port["excite"] == 1 and source is None:
            current = read_probe(folder / f"port_it_{port['number']}")
            source = rows[:, 1] + port["ohm"] * np.interp(time, current[:, 0], current[:, 1])
    if source is None or time is None:
        raise ValueError(f"{folder}: no driving port in run.json")
    return Run(info, time, voltage, source)
