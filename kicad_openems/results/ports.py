"""Read a finished run and answer simple questions about it."""
import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
from numpy.typing import NDArray

from ..simulate.jobs import read_probe

Array = NDArray[np.float64]


STILL = 1e-3                         # of the pulse: what may be left at the end. The next driver starts on top of it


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
        if self.tail() > STILL:
            out.append(f"{self.tail():.2%} of the pulse is still ringing at the end: raise pulse.time_ns, or set pulse.max_ns")
        return out

    def peak(self, port: str) -> float:
        """Largest voltage at a port, relative to the largest at the source."""
        return float(np.abs(self.voltage[port]).max() / np.abs(self.source).max())

    def settled(self, seconds: float) -> bool:
        """Whether the driven nets were quiet all through the last `seconds`: two tones can cancel for a moment."""
        return self.tail(last=min(1.0, seconds / float(self.time[-1]))) <= STILL

    def tail(self, quiet: bool = False, last: float = 0.05) -> float:
        """What is left at the end, relative to the peak, on the nets that something drives. Should be tiny, or the simulated time is too short.

        `last`: how much of the time counts as the end.
        `quiet`: on those that nothing drives. One of them can be a short at its capacitors and open at the chips, like VREF. That rings
        for long, and nothing is wrong. But whatever comes next in the same simulation would start with it."""
        if not all(np.isfinite(v).all() for v in self.voltage.values()):
            return math.inf                                      # the solver blew up
        end = self.time > (1 - last) * self.time[-1]
        names = [port["name"] for port in self.info["ports"] if (port["net"] in self.info.get("quiet", [])) == quiet]
        return max((float(np.abs(self.voltage[name][end]).max()) for name in names), default=0.0) / float(np.abs(self.source).max())


def _area(values: Array, time: Array) -> float:
    return float(((values[1:] + values[:-1]) / 2 * np.diff(time)).sum())


def load(folder: str | Path) -> Run:
    folder = Path(folder)
    info = json.loads((folder / "run.json").read_text())
    probes = {port["name"]: read_probe(folder / f"port_ut_{port['number']}") for port in info["ports"]}
    rows = min(map(len, probes.values()), default=0)             # a run can end after the last sample of some probes only
    if rows < 2 or max(map(len, probes.values())) - rows > 1:
        raise ValueError(f"{folder}: some probes stop early")
    time = next(iter(probes.values()))[:rows, 0]
    voltage = {name: probe[:rows, 1] for name, probe in probes.items()}
    source = None
    for port in info["ports"]:
        if port["excite"] == 1 and source is None:
            current = read_probe(folder / f"port_it_{port['number']}")
            volts = voltage[port["name"]]
            into_itself = port.get("pf", 0) * 1e-12 * np.gradient(volts, time)         # its own capacitance, before the probe
            source = volts + port["ohm"] * (np.interp(time, current[:, 0], current[:, 1]) + into_itself)
    if source is None:
        raise ValueError(f"{folder}: no driving port in run.json")
    return Run(info, time, voltage, source)
