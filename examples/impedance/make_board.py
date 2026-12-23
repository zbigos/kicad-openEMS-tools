#!/usr/bin/env python3
"""Write board.kicad_pcb: straight 0.36 mm traces, 15 and 30 mm long, 0.2 mm above a ground plane."""
from pathlib import Path

FONT = "(effects (font (size 0.6 0.6) (thickness 0.1)))"


def part(ref: str, x: float, y0: float, side: int, net: str) -> str:
    """A part with a signal pad on the trace and a ground pad with a via on either side of it."""
    pads = f'    (pad "1" smd rect (at 0 0) (size 0.36 0.36) (layers "F.Cu" "F.Mask") ({net}))\n'
    pads += "".join(f'    (pad "{n}" smd rect (at {side * 0.2} {y}) (size 0.5 0.5) (layers "F.Cu" "F.Mask") (net 1 "GND"))\n'
                    for n, y in ((2, -0.9), (3, 0.9)))
    return (f'  (footprint "demo:{ref}" (layer "F.Cu") (at {x} {y0})\n    (attr smd)\n'
            f'    (fp_text reference "{ref}" (at 0 -2) (layer "F.SilkS") {FONT})\n'
            f'    (fp_text value "{ref}" (at 0 2) (layer "F.Fab") {FONT})\n{pads}  )\n'
            + "".join(f'  (via (at {x + side * 0.2} {y0 + y}) (size 0.4) (drill 0.2) (layers "F.Cu" "B.Cu") (net 1))\n'
                      for y in (-0.9, 0.9)))


Path(__file__).with_name("board.kicad_pcb").write_text("""(kicad_pcb (version 20221018) (generator make_board)
  (general (thickness 0.27))
  (paper "A4")
  (layers (0 "F.Cu" signal) (31 "B.Cu" power) (36 "B.SilkS" user) (37 "F.SilkS" user) (38 "B.Mask" user) (39 "F.Mask" user)
    (44 "Edge.Cuts" user) (49 "F.Fab" user))
  (setup
    (stackup
      (layer "F.Cu" (type "copper") (thickness 0.035))
      (layer "dielectric 1" (type "core") (thickness 0.2) (material "FR4") (epsilon_r 4.3) (loss_tangent 0.02))
      (layer "B.Cu" (type "copper") (thickness 0.035))
    )
    (pad_to_mask_clearance 0)
  )
  (net 0 "") (net 1 "GND") (net 2 "SHORT") (net 3 "LONG")
""" + part("U1", 20, 20, -1, 'net 2 "SHORT"') + part("U2", 35, 20, 1, 'net 2 "SHORT"')
    + part("U3", 20, 26, -1, 'net 3 "LONG"') + part("U4", 50, 26, 1, 'net 3 "LONG"')
    + """  (segment (start 20 20) (end 35 20) (width 0.36) (layer "F.Cu") (net 2))
  (segment (start 20 26) (end 50 26) (width 0.36) (layer "F.Cu") (net 3))
  (zone (net 1) (net_name "GND") (layer "B.Cu") (hatch edge 0.5) (connect_pads yes (clearance 0.2)) (min_thickness 0.2)
    (fill yes (thermal_gap 0.2) (thermal_bridge_width 0.2)) (polygon (pts (xy 17.2 17.2) (xy 52.8 17.2) (xy 52.8 28.8) (xy 17.2 28.8))))
  (gr_rect (start 17 17) (end 53 29) (stroke (width 0.05) (type default)) (fill none) (layer "Edge.Cuts"))
)
""")
