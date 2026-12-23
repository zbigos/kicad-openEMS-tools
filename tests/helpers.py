"""Shared by the tests: the example, and small boards and folders to try things on."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXAMPLE = ROOT / "examples/three_traces"

SMALL = """
board: {board}
planes: [In1.Cu, In2.Cu]
ac_ground: GND
mesh: {{xy_mm: 0.1, via_clearance_mm: 0.2}}
groups:
  traces:
    nets: [A, B, C]
    scenarios:
      forward: {{drive: U1, loads: {{U1: {{ohm: 40}}, U2: {{ohm: 60, pf: 1.5}}}}}}
"""


def small_config(tmp_path, **replace):
    """The example's board with one scenario. replace: {old text: new text} pairs as old=..., new=..."""
    text = SMALL.format(board=EXAMPLE / "board.kicad_pcb")
    if replace:
        assert replace["old"] in text
        text = text.replace(replace["old"], replace["new"])
    path = tmp_path / "config.yaml"
    path.write_text(text)
    return path


def fake_run(folder, driver="A"):
    folder.mkdir(parents=True)
    (folder / "port_ut_0").write_text("% t\tv\n0\t0\n1e-12\t0.5\n")
    (folder / "run.json").write_text(json.dumps(dict(group="g", scenario="s", driver=driver, ports=[])))
    return folder


def pour(layer, x0, x1, net="GND", y0=18.2, y1=23.8):
    """A filled rectangle of a zone, as KiCad saves it."""
    points = " ".join(f"(xy {x} {y})" for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1)))
    number = 1 if net == "GND" else 9
    return (f'  (zone (net {number}) (net_name "{net}") (layer "{layer}") '
            f'(filled_polygon (layer "{layer}") (pts {points})))\n')


def board_with(tmp_path, *pours, edit=lambda text: text):
    """The example's board with filled copper added, and optionally edited."""
    text = edit((EXAMPLE / "board.kicad_pcb").read_text().rstrip()[:-1])
    path = tmp_path / "board.kicad_pcb"
    path.write_text(text.replace('  (net 4 "C")', '  (net 4 "C")\n  (net 9 "+1V5")', 1) + "".join(pours) + ")\n")
    return path


def config_for(tmp_path, board, real_planes=True, planes="[In1.Cu, In2.Cu]"):
    path = small_config(tmp_path, old=str(EXAMPLE / "board.kicad_pcb"), new=str(board))
    path.write_text(path.read_text().replace("[In1.Cu, In2.Cu]", planes) + f"real_planes: {str(real_planes).lower()}\n")
    return path
