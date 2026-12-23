#!/usr/bin/env python3
"""Compare simulated traces with the textbook: impedance, speed, and for a pair the coupling.

    kicad-openems run examples/impedance/config.yaml && python examples/impedance/check.py

Pads, vias and packages add a little of their own at both ends. Comparing a 15 mm trace with a 30 mm one takes that out.
"""
from pathlib import Path

import numpy as np
import textbook

from kicad_openems import results

HEIGHT, THICKNESS, ER, PITCH, DIFFERENCE = 0.2, 0.035, 4.3, 0.5685, 15.0       # mm; see make_board.py
FREQUENCIES = np.linspace(0.5e9, 4e9, 8)


def expected():
    """{name: (impedance, er_eff)}"""
    even, odd = textbook.microstrip_pair(0.36, PITCH - 0.36, HEIGHT, THICKNESS, ER)
    return {"top layer": textbook.microstrip(0.36, HEIGHT, THICKNESS, ER),
            "inner layer": textbook.stripline(0.19, HEIGHT, THICKNESS, ER), "pair, even": even, "pair, odd": odd}


def coupling(even, odd):
    """The part of a long edge that a neighbour sees at its near end, if both are matched."""
    return (even[0] - odd[0]) / (even[0] + odd[0]) / 2


def chain_matrices(folder, neighbour=0):
    """The two-port of a line, from the voltages and currents at both ends. It is the same seen from either end.

    For a pair, `neighbour` 1 adds the other trace and -1 subtracts it. That gives the even and the odd mode, which do
    not mix because the two traces are alike.
    """
    run = results.load(folder)
    near, far = sorted((port for port in run.info["ports"] if port["net"] == folder.name), key=lambda port: -port["excite"])

    def spectrum(kind, port):
        total = 0
        for other in run.info["ports"]:
            weight = 1 if other is port else neighbour if other["ref"] == port["ref"] else 0
            if weight:
                time, value = np.loadtxt(folder / f"port_{kind}_{other['number']}", comments="%").T
                total = total + weight * (value * np.exp(-2j * np.pi * FREQUENCIES[:, None] * time)).sum(1)
        return total

    v1, v2 = spectrum("ut", near), spectrum("ut", far)
    # openEMS counts both currents from the part into the pad. The near one enters the line, the far one should leave it
    i1, i2 = spectrum("it", near), -spectrum("it", far)
    d = v1 * i2 + v2 * i1
    a = (v1 * i1 + v2 * i2) / d
    return np.moveaxis(np.array([[a, (v1**2 - v2**2) / d], [(i1**2 - i2**2) / d, a]]), 2, 0)


def root(m):
    """The square root of a 2 x 2 matrix close to the identity."""
    s = np.sqrt(np.linalg.det(m) + 0j)
    return (m + s * np.eye(2)) / np.sqrt(np.trace(m) + 2 * s)


def compare(shorts, longs):
    """Impedance and effective permittivity of the trace alone, averaged over the frequencies."""
    impedance, er_eff = [], []
    for f, short, long in zip(FREQUENCIES, shorts, longs):
        end = np.linalg.inv(root(short @ np.linalg.inv(long) @ short))      # both ends with no line between them
        line = end @ short @ end
        impedance.append(np.sqrt(line[0, 1] / line[1, 0]).real)
        phase = abs(np.arccosh(line[0, 0]).imag)
        er_eff.append((phase / (2 * np.pi * f) * 299792458e3 / DIFFERENCE) ** 2)
    return float(np.mean(impedance)), float(np.mean(er_eff))


def simulated(runs):
    """The same as `expected`, from finished runs."""
    cases = {"top layer": ("line", "LINE", 0), "inner layer": ("deep", "DEEP", 0),
             "pair, even": ("pair", "P", 1), "pair, odd": ("pair", "P", -1)}
    return {name: compare(*(chain_matrices(runs / f"{group}{length}/forward/{net}{length}", neighbour) for length in (15, 30)))
            for name, (group, net, neighbour) in cases.items()}


if __name__ == "__main__":
    got, book = simulated(Path(__file__).parent / "work/runs"), expected()
    print("              impedance (ohm)           er_eff\n              simulated  textbook       simulated  textbook")
    for name in book:
        (z, e), (z_book, e_book) = got[name], book[name]
        print(f"{name:12}  {z:9.1f}  {z_book:8.1f} {100 * (z / z_book - 1):+4.0f} %  {e:7.2f}  {e_book:8.2f} "
              f"{100 * (e / e_book - 1):+4.0f} %")
    print(f"coupling of the pair: {100 * coupling(got['pair, even'], got['pair, odd']):.1f} %, "
          f"textbook {100 * coupling(book['pair, even'], book['pair, odd']):.1f} %")
