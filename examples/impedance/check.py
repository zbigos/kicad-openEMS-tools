#!/usr/bin/env python3
"""Compare the simulated impedance and speed of a plain trace with the textbook.

    kicad-openems run examples/impedance/config.yaml && python examples/impedance/check.py

Pads and packages add a little of their own at both ends. Comparing a 15 mm trace with a 30 mm one takes that out.
"""
import math
from pathlib import Path

import numpy as np

from kicad_openems import results

WIDTH, HEIGHT, THICKNESS, ER, DIFFERENCE = 0.36, 0.2, 0.035, 4.3, 15.0      # mm; see make_board.py
FREQUENCIES = np.linspace(0.5e9, 4e9, 8)


def textbook():
    """Impedance and effective permittivity of a microstrip (Hammerstad and Jensen, 1980)."""
    t, u = THICKNESS / HEIGHT, WIDTH / HEIGHT
    wider = t / math.pi * math.log(1 + 4 * math.e / t * math.tanh(math.sqrt(6.517 * u)) ** 2)
    u += wider * (1 + 1 / math.cosh(math.sqrt(ER - 1))) / 2
    a = 1 + math.log((u**4 + (u / 52) ** 2) / (u**4 + 0.432)) / 49 + math.log(1 + (u / 18.1) ** 3) / 18.7
    b = 0.564 * ((ER - 0.9) / (ER + 3)) ** 0.053
    er_eff = (ER + 1) / 2 + (ER - 1) / 2 * (1 + 10 / u) ** (-a * b)
    f = 6 + (2 * math.pi - 6) * math.exp(-((30.666 / u) ** 0.7528))
    return 376.73 / (2 * math.pi * math.sqrt(er_eff)) * math.log(f / u + math.sqrt(1 + 4 / u**2)), er_eff


def chain_matrices(folder):
    """The two-port of a line, from the voltages and currents at both ends. It is the same seen from either end."""
    run = results.load(folder)
    near, far = sorted(run.info["ports"], key=lambda port: -port["excite"])

    def spectrum(kind, port):
        time, value = np.loadtxt(folder / f"port_{kind}_{port['number']}", comments="%").T
        return (value * np.exp(-2j * np.pi * FREQUENCIES[:, None] * time)).sum(1)

    v1, v2 = spectrum("ut", near), spectrum("ut", far)
    # openEMS counts both currents from the pad up into the part. The far one leaves the line, the near one enters it
    i1, i2 = -spectrum("it", near), spectrum("it", far)
    d = v1 * i2 + v2 * i1
    a = (v1 * i1 + v2 * i2) / d
    return np.moveaxis(np.array([[a, (v1**2 - v2**2) / d], [(i1**2 - i2**2) / d, a]]), 2, 0)


def root(m):
    """The square root of a 2 x 2 matrix close to the identity."""
    s = np.sqrt(np.linalg.det(m) + 0j)
    return (m + s * np.eye(2)) / np.sqrt(np.trace(m) + 2 * s)


def simulated(runs):
    """Impedance and effective permittivity of the trace alone, averaged over the frequencies."""
    impedance, er_eff = [], []
    for f, short, long in zip(FREQUENCIES, chain_matrices(runs / "short/forward/SHORT"), chain_matrices(runs / "long/forward/LONG")):
        end = np.linalg.inv(root(short @ np.linalg.inv(long) @ short))      # both ends with no line between them
        line = end @ short @ end
        impedance.append(np.sqrt(line[0, 1] / line[1, 0]).real)
        phase = abs(np.arccosh(line[0, 0]).imag)
        er_eff.append((phase / (2 * np.pi * f) * 299792458e3 / DIFFERENCE) ** 2)
    return float(np.mean(impedance)), float(np.mean(er_eff))


if __name__ == "__main__":
    (z, e), (z_book, e_book) = simulated(Path(__file__).parent / "work/runs"), textbook()
    print(f"            simulated  textbook")
    print(f"impedance   {z:6.1f}     {z_book:6.1f}  ohm   {100 * (z / z_book - 1):+.1f} %")
    print(f"er_eff      {e:6.2f}     {e_book:6.2f}        {100 * (e / e_book - 1):+.1f} %")
