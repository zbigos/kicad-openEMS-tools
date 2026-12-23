#!/usr/bin/env python3
"""Write board.kicad_pcb: straight traces 15 and 30 mm long, whose impedance is in the textbook.

LINE is on the top layer, 0.2 mm above a plane. DEEP is on In2, halfway between two planes. P and N are a pair on the
top layer, side by side.
"""
from pathlib import Path

FONT = "(effects (font (size 0.6 0.6) (thickness 0.1)))"
SHAPES = {"LINE": 0.36, "DEEP": 0.19, "PAIR": 0.36}       # widths. With xy_mm 0.0568, all are a whole number of cells
PITCH = 0.5685                                            # of the pair: 10 cells
NETS = ["GND"] + [f"{name}{length}" for name in ("LINE", "DEEP", "P", "N") for length in (15, 30)]


def net(name: str) -> str:
    return f'(net {NETS.index(name) + 1} "{name}")'


def part(ref: str, x: float, y0: float, side: int, signals: dict[str, float]) -> str:
    """A part with signal pads on the traces, and outside them a ground pad with a via on either side."""
    edge = max(signals.values()) + 0.9
    pads = [(0, y, 0.36, name) for name, y in signals.items()] + [(side * 0.2, y, 0.5, "GND") for y in (-edge, edge)]
    text = "".join(f'    (pad "{i}" smd rect (at {dx} {y:.5g}) (size {size} {size}) (layers "F.Cu" "F.Mask") {net(name)})\n'
                   for i, (dx, y, size, name) in enumerate(pads, 1))
    vias = "".join(f'  (via (at {x + side * 0.2} {y0 + y:.6g}) (size 0.4) (drill 0.2) (layers "F.Cu" "B.Cu") (net 1))\n'
                   for y in (-edge, edge))
    return (f'  (footprint "demo:{ref}" (layer "F.Cu") (at {x} {y0})\n    (attr smd)\n'
            f'    (fp_text reference "{ref}" (at 0 -2.2) (layer "F.SilkS") {FONT})\n'
            f'    (fp_text value "{ref}" (at 0 2.2) (layer "F.Fab") {FONT})\n{text}  )\n{vias}')


def lines(shape: str, length: int, number: int, y0: float) -> str:
    """One shape at one length, between two parts of its own."""
    half = PITCH / 2
    signals = {f"P{length}": -half, f"N{length}": half} if shape == "PAIR" else {f"{shape}{length}": 0.0}
    layer = "In2.Cu" if shape == "DEEP" else "F.Cu"
    out = part(f"U{number}", 20, y0, -1, signals) + part(f"U{number + 1}", 20 + length, y0, 1, signals)
    for name, y in signals.items():
        index = NETS.index(name) + 1
        out += (f'  (segment (start 20 {y0 + y:.6g}) (end {20 + length} {y0 + y:.6g}) (width {SHAPES[shape]}) '
                f'(layer "{layer}") (net {index}))\n')
        if shape == "DEEP":
            out += "".join(f'  (via blind (at {x} {y0}) (size 0.3) (drill 0.15) (layers "F.Cu" "In2.Cu") (net {index}))\n'
                           for x in (20, 20 + length))
    return out


def board() -> str:
    copper = [("F.Cu", 0, "signal"), ("In1.Cu", 1, "power"), ("In2.Cu", 2, "signal"), ("B.Cu", 31, "power")]
    others = [("B.SilkS", 36), ("F.SilkS", 37), ("B.Mask", 38), ("F.Mask", 39), ("Edge.Cuts", 44), ("F.Fab", 49)]
    stack = []
    for i, (name, _, _) in enumerate(copper):
        if i:
            stack.append(f'      (layer "dielectric {i}" (type "core") (thickness 0.2) (material "FR4") (epsilon_r 4.3) '
                         "(loss_tangent 0.02))\n")
        stack.append(f'      (layer "{name}" (type "copper") (thickness 0.035))\n')
    numbers = [(shape, length) for shape in SHAPES for length in (15, 30)]
    bottom = 20 + 6 * len(numbers) - 3
    zones = "".join(
        f'  (zone (net 1) (net_name "GND") (layer "{layer}") (hatch edge 0.5) (connect_pads yes (clearance 0.2)) '
        "(min_thickness 0.2)\n    (fill yes (thermal_gap 0.2) (thermal_bridge_width 0.2)) "
        f"(polygon (pts (xy 17.2 17.2) (xy 52.8 17.2) (xy 52.8 {bottom - 0.2}) (xy 17.2 {bottom - 0.2}))))\n"
        for layer in ("In1.Cu", "B.Cu"))
    return ('(kicad_pcb (version 20221018) (generator make_board)\n  (general (thickness 0.74))\n  (paper "A4")\n  (layers '
            + " ".join(f'({number} "{name}" {kind})' for name, number, kind in copper) + "\n    "
            + " ".join(f'({number} "{name}" user)' for name, number in others) + ")\n"
            + "  (setup\n    (stackup\n" + "".join(stack) + "    )\n    (pad_to_mask_clearance 0)\n  )\n"
            + '  (net 0 "")\n' + "".join(f"  {net(name)}\n" for name in NETS)
            + "".join(lines(shape, length, 2 * i + 1, 20 + 6 * i) for i, (shape, length) in enumerate(numbers)) + zones
            + f'  (gr_rect (start 17 17) (end 53 {bottom}) (stroke (width 0.05) (type default)) (fill none) '
              '(layer "Edge.Cuts"))\n)\n')


if __name__ == "__main__":
    Path(__file__).with_name("board.kicad_pcb").write_text(board())
