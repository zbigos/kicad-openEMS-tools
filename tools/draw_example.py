#!/usr/bin/env python3
"""Draw docs/img/three_traces.png from the finished example: the board, and what every pad sees when A is driven.

    kicad-openems run examples/three_traces/config.yaml && python tools/draw_example.py       (needs matplotlib)
"""
from pathlib import Path

import matplotlib.pyplot as plt

from kicad_openems import board, results

ROOT = Path(__file__).resolve().parent.parent
EXAMPLE = ROOT / "examples/three_traces"
COLOURS = {"A": "#1c7ed6", "B": "#e8590c", "C": "#2f9e44", "GND": "#adb5bd"}

b = board.load(EXAMPLE / "board.kicad_pcb")
run = results.load(EXAMPLE / "work/runs/traces/forward/A")
fig, (top, left, right) = plt.subplots(1, 3, figsize=(16, 4), width_ratios=[1.5, 1, 1])

for pad in b.pads:
    top.fill(*zip(*pad.outline()), color=COLOURS[pad.net], zorder=2)
for track in b.tracks:
    top.plot(*zip(*track.points), color=COLOURS[track.net], lw=5, solid_capstyle="round", zorder=3,
             alpha=1 if track.layer == "F.Cu" else 0.35)
for via in b.vias:
    top.scatter(*via.at, s=90, color="white", edgecolor=COLOURS[via.net], lw=2, zorder=4)
for text, x, y in (("U1 drives", 19.9, 19.5), ("U2 receives", 27.1, 19.5), ("R1 50 ohm", 26, 23.65), ("A", 23.4, 20.0),
                   ("B", 23.4, 21.0), ("C (bottom layer)", 23.25, 21.8)):
    top.text(x, y, text, ha="center", fontsize=10, weight="bold")
top.set(aspect="equal", xlim=(18, 29), ylim=(24.2, 19), title="Three traces (mm)")

for axis, nets, scale, title in ((left, "A", 1, "A is driven: voltage at its pads (pulse = 1)"),
                                 (right, "BC", 100, "Quiet traces, in % of the pulse")):
    for port in run.info["ports"]:
        if port["net"] in nets:
            axis.plot(run.time * 1e9, scale * run.voltage[port["name"]] / abs(run.source).max(), label=port["name"],
                      color=COLOURS[port["net"]], ls="-" if port["ref"] == "U1" else "--" if port["ref"] == "U2" else ":")
    axis.set(title=title, xlabel="ns")
    axis.legend(fontsize=9)
    axis.grid(alpha=0.3)
fig.tight_layout()
fig.savefig(ROOT / "docs/img/three_traces.png", dpi=90)
