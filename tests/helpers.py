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
