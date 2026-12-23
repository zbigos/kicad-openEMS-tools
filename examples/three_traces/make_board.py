#!/usr/bin/env python3
"""Write board.kicad_pcb: three 0.2 mm traces from a driver (U1) to a receiver (U2) on a four-layer board.

A and B run 0.2 mm apart for 5 mm. C keeps its distance, crosses to the bottom layer and back, has a curve, and ends in
a 50 ohm resistor to ground as well as the receiver.
"""
from pathlib import Path

TEXT = "(effects (font (size 0.6 0.6) (thickness 0.1)))"
NETS = ["", "GND", "A", "B", "C"]
out: list[str] = []


def net(name: str) -> str:
    return f'(net {NETS.index(name)} "{name}")'


def segment(name: str, layer: str, *points: tuple[float, float]) -> None:
    for (x0, y0), (x1, y1) in zip(points, points[1:]):
        out.append(f'  (segment (start {x0} {y0}) (end {x1} {y1}) (width 0.2) (layer "{layer}") (net {NETS.index(name)}))')


def via(name: str, x: float, y: float) -> None:
    out.append(f'  (via (at {x} {y}) (size 0.4) (drill 0.2) (layers "F.Cu" "B.Cu") (net {NETS.index(name)}))')


def footprint(ref: str, value: str, x: float, y: float, pads: list[tuple[str, float, float, str]]) -> None:
    lines = [f'  (footprint "demo:{ref}" (layer "F.Cu") (at {x} {y})',
             "    (attr smd)",
             f'    (fp_text reference "{ref}" (at 0 -1.6) (layer "F.SilkS") {TEXT})',
             f'    (fp_text value "{value}" (at 0 1.6) (layer "F.Fab") {TEXT})']
    lines += [f'    (pad "{number}" smd rect (at {px} {py}) (size 0.4 0.3) (layers "F.Cu" "F.Paste" "F.Mask") {net(name)})'
              for number, px, py, name in pads]
    out.append("\n".join(lines) + "\n  )")


HEAD = """(kicad_pcb (version 20221018) (generator make_board)
  (general (thickness 0.8))
  (paper "A4")
  (layers
    (0 "F.Cu" signal) (1 "In1.Cu" power) (2 "In2.Cu" power) (31 "B.Cu" signal)
    (34 "B.Paste" user) (35 "F.Paste" user) (36 "B.SilkS" user "B.Silkscreen") (37 "F.SilkS" user "F.Silkscreen")
    (38 "B.Mask" user) (39 "F.Mask" user) (44 "Edge.Cuts" user) (49 "F.Fab" user)
  )
  (setup
    (stackup
      (layer "F.Mask" (type "Top Solder Mask") (thickness 0.01))
      (layer "F.Cu" (type "copper") (thickness 0.035))
      (layer "dielectric 1" (type "prepreg") (thickness 0.11) (material "FR4") (epsilon_r 4.3) (loss_tangent 0.02))
      (layer "In1.Cu" (type "copper") (thickness 0.035))
      (layer "dielectric 2" (type "core") (thickness 0.4) (material "FR4") (epsilon_r 4.5) (loss_tangent 0.02))
      (layer "In2.Cu" (type "copper") (thickness 0.035))
      (layer "dielectric 3" (type "prepreg") (thickness 0.11) (material "FR4") (epsilon_r 4.3) (loss_tangent 0.02))
      (layer "B.Cu" (type "copper") (thickness 0.035))
      (layer "B.Mask" (type "Bottom Solder Mask") (thickness 0.01))
      (copper_finish "None")
      (dielectric_constraints no)
    )
    (pad_to_mask_clearance 0)
  )"""


def zone(layer: str) -> str:
    corners = [(18.2, 18), (28.8, 18), (28.8, 24), (18.2, 24)]
    points = " ".join(f"(xy {x} {y})" for x, y in corners)
    return (f'  (zone (net 1) (net_name "GND") (layer "{layer}") (hatch edge 0.5) (connect_pads yes (clearance 0.15)) '
            f"(min_thickness 0.15) (fill yes (thermal_gap 0.2) (thermal_bridge_width 0.2)) (polygon (pts {points})))")


out += [HEAD, *(f'  (net {i} "{name}")' for i, name in enumerate(NETS))]
footprint("U1", "driver", 20, 21, [("1", 0, -1, "A"), ("2", 0, -0.5, "B"), ("3", 0, 1, "C"),
                                   ("4", -0.8, -0.75, "GND"), ("5", -0.8, 1, "GND")])
footprint("U2", "receiver", 27, 21, [("1", 0, -1, "A"), ("2", 0, -0.5, "B"), ("3", 0, 1, "C"),
                                     ("4", 0.8, -0.75, "GND"), ("5", 0.8, 1, "GND")])
footprint("R1", "50R", 26, 23, [("1", 0.4, 0, "C"), ("2", -0.4, 0, "GND")])
segment("A", "F.Cu", (20, 20), (20.5, 20), (20.7, 20.2), (26.3, 20.2), (26.5, 20), (27, 20))
segment("B", "F.Cu", (20, 20.5), (20.6, 20.5), (20.7, 20.6), (26.3, 20.6), (26.4, 20.5), (27, 20.5))
segment("C", "F.Cu", (20, 22), (22, 22))
via("C", 22, 22)
segment("C", "B.Cu", (22, 22), (24.5, 22))
via("C", 24.5, 22)
segment("C", "F.Cu", (24.5, 22), (25.4, 22))
out.append('  (arc (start 25.4 22) (mid 26.107107 22.292893) (end 26.4 23) (width 0.2) (layer "F.Cu") (net 4))')
segment("C", "F.Cu", (26.107107, 22.292893), (26.4, 22), (27, 22))
for x, y in ((19.2, 20.25), (19.2, 22), (27.8, 20.25), (27.8, 22), (25.6, 23), (21.5, 22.6), (25, 22.6)):
    via("GND", x, y)
out += [zone("In1.Cu"), zone("In2.Cu")]
out.append('  (gr_rect (start 18 17.8) (end 29 24.2) (stroke (width 0.05) (type default)) (fill none) (layer "Edge.Cuts"))')
out.append(")")
Path(__file__).with_name("board.kicad_pcb").write_text("\n".join(out) + "\n")
