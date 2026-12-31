"""Real planes, blind vias, and copper that lies exactly on the mesh."""
import random
from types import SimpleNamespace

import numpy as np
import pytest

from helpers import EXAMPLE, board_with, config_for, pour
from kicad_openems import board, results
from kicad_openems.board import Layer, Via
from kicad_openems.board.stackup import Stackup
from kicad_openems.cli import main
from kicad_openems.config import Mesh
from kicad_openems.config import load as load_config
from kicad_openems.model.geometry import Region, clip, grid_of, inside
from kicad_openems.model.planes import connects
from kicad_openems.simulate import schedule
from kicad_openems.simulate.jobs import jobs_of

SPLIT = (pour("In1.Cu", 18.2, 23.2), pour("In1.Cu", 23.8, 28.8), pour("In2.Cu", 18.2, 28.8))
SOLID = (pour("In1.Cu", 18.2, 28.8), pour("In2.Cu", 18.2, 28.8))
RUN = "work/runs/traces/forward"


def model_of(path):
    config = load_config(path)
    b = board.load(config.board)
    return jobs_of(config, b)[0].model(config, b)


def bury(ends):
    """Move the middle of trace C from the bottom layer to In2, reached by vias that go from one end to the other."""
    def edit(text):
        text = text.replace('(width 0.2) (layer "B.Cu") (net 4)', '(width 0.2) (layer "In2.Cu") (net 4)')
        return "\n".join(line.replace("(via (at", "(via blind (at").replace('"F.Cu" "B.Cu"', ends)
                         if line.startswith("  (via") and "(net 4)" in line else line for line in text.split("\n"))
    return edit


def test_every_copper_layer_is_exactly_on_a_mesh_line():
    """openEMS drops flat copper that is off by the last digit of a float."""
    pick = random.Random(1)
    for _ in range(300):
        layers = [Layer("L0", True, 0.035)]
        for i in range(1, pick.choice((2, 4, 10))):
            layers += [Layer(f"d{i}", False, pick.randint(50, 900) / 1000, 4.3), Layer(f"L{i}", True, pick.choice((0.0152, 0.035)))]
        stackup = Stackup(layers, ["L1"])
        assert set(stackup.z.values()) <= set(grid_of(Region(0, 1, 0, 1), stackup, Mesh()).z.tolist())


def test_ground_sheets_that_openems_drops_are_reported(tmp_path):
    log = "Warning: Unused primitive (type: Box) detected in property: plane_In1.Cu!\n"
    (tmp_path / "solver.log").write_text(log)
    batch = SimpleNamespace(folder=tmp_path, name="g/s", drivers=[], job=None)
    said = []
    schedule._finish(SimpleNamespace(batch=batch, log=open(tmp_path / "x", "w")), said.append)
    assert "left out the ground sheet of In1.Cu" in said[0]


def test_reads_filled_zones_and_blind_vias(tmp_path):
    b = board.load(board_with(tmp_path, *SPLIT, edit=bury('"F.Cu" "In2.Cu"')))
    assert [(p.net, p.layer) for p in b.pours] == [("GND", "In1.Cu"), ("GND", "In1.Cu"), ("GND", "In2.Cu")]
    assert {via.ends for via in b.vias if via.net == "C"} == {("F.Cu", "In2.Cu")}
    assert {via.ends for via in b.vias if via.net == "GND"} == {("F.Cu", "B.Cu")}
    kicad = board.load(EXAMPLE.parent / "blender_demo/blender_demo.kicad_pcb")
    assert [p.layer for p in kicad.pours] == ["In1.Cu", "In2.Cu"]


def test_points_in_a_jagged_outline():
    """Against the plain rule: a point is inside if a line to the left crosses an odd number of edges."""
    random = np.random.default_rng(1)
    outline = [(float(x), float(y)) for x, y in random.integers(0, 9, (60, 2)) / 2]       # many corners share a height
    points = random.integers(0, 17, (300, 2)) / 4 + (0.01, 0)
    def plain(x, y):
        return sum((ay > y) != (by > y) and x < ax + (y - ay) * (bx - ax) / (by - ay)
                   for (ax, ay), (bx, by) in zip(outline[-1:] + outline[:-1], outline)) % 2 == 1
    assert inside(outline, points).tolist() == [plain(x, y) for x, y in points]


def test_holes_joined_by_a_slit_are_outside():
    square = [(0, 0), (4, 0), (4, 4), (0, 4), (0, 2), (1, 2), (1, 3), (3, 3), (3, 1), (1, 1), (1, 2), (0, 2)]
    points = np.array([(0.5, 0.5), (2, 2), (3.5, 2), (0.5, 2.5), (5, 2)])
    assert inside(square, points).tolist() == [True, False, True, True, False]
    cut = clip(square, Region(2, 9, -1, 9))
    assert inside(cut, points).tolist() == [False, False, True, False, False] and min(x for x, _ in cut) == 2


def test_vias_connect_only_to_their_own_copper(tmp_path):
    pours = board.load(board_with(tmp_path, *SPLIT)).pours
    assert connects(Via("GND", (20, 21), 0.4), "In1.Cu", pours)
    assert connects(Via("GND", (23.3, 21), 0.4), "In1.Cu", pours)            # only its rim
    assert not connects(Via("GND", (23.5, 21), 0.4), "In1.Cu", pours)        # in the gap
    assert not connects(Via("+1V5", (20, 21), 0.4), "In1.Cu", pours)


def test_solid_planes_warn_about_splits(tmp_path):
    split = config_for(tmp_path, board_with(tmp_path, *SPLIT), real_planes=False)
    warnings = "\n".join(model_of(split).warnings())
    assert "A on F.Cu crosses between two pieces of GND on In1.Cu, near (23.8, 20.2)" in warnings
    assert "real_planes: true" in warnings and "B.Cu" not in warnings
    assert model_of(config_for(tmp_path, board_with(tmp_path, *SPLIT))).warnings() == []
    assert model_of(config_for(tmp_path, board_with(tmp_path, *SOLID), real_planes=False)).warnings() == []


def test_supply_planes_count_only_as_ac_ground(tmp_path):
    parts = SPLIT[0], pour("In1.Cu", 23.8, 28.8, net="+1V5"), SPLIT[2]
    path = config_for(tmp_path, board_with(tmp_path, *parts))
    assert any("+1V5" in warning for warning in model_of(path).warnings()) and len(model_of(path).pours) == 2
    path.write_text(path.read_text().replace("ac_ground: GND", r"ac_ground: 'GND|\+.*'"))
    assert model_of(path).warnings() == [] and len(model_of(path).pours) == 3


def test_unfilled_zones_and_unknown_layers_are_errors(tmp_path, capsys):
    assert main(["plan", str(config_for(tmp_path, EXAMPLE / "board.kicad_pcb"))]) == 2
    assert "fill all zones" in capsys.readouterr().err
    with pytest.raises(ValueError, match="In9.Cu"):
        Stackup(board.load(EXAMPLE / "board.kicad_pcb").stackup, []).between(("F.Cu", "In9.Cu"))


def simulate(folder, path):
    pytest.importorskip("openEMS")
    assert main(["run", str(path)]) == 0
    return {net: results.load(folder / RUN / net) for net in "ABC"}


@pytest.mark.solver
def test_real_planes_match_solid_ones_until_they_are_split(tmp_path):
    solid, real, split = (tmp_path / name for name in ("solid", "real", "split"))
    for folder in (solid, real, split):
        folder.mkdir()
    kicad = EXAMPLE.parent / "blender_demo/blender_demo.kicad_pcb"
    a = simulate(solid, config_for(solid, kicad, real_planes=False))["A"]
    b = simulate(real, config_for(real, kicad))["A"]
    c = simulate(split, config_for(split, board_with(split, *SPLIT)))["A"]
    for port in a.voltage:
        assert b.peak(port) == pytest.approx(a.peak(port), abs=1e-3)
    assert c.problems() == [] and c.peak("B.U2.2") > 1.4 * a.peak("B.U2.2")


@pytest.mark.solver
@pytest.mark.parametrize("ends, reaches", [('"F.Cu" "In2.Cu"', True), ('"F.Cu" "In1.Cu"', False)])
def test_blind_vias_reach_only_their_layers(tmp_path, ends, reaches):
    """A via that stops too early leaves C open. Then that is no result."""
    path = config_for(tmp_path, board_with(tmp_path, edit=bury(ends)), real_planes=False, planes="[In1.Cu]")
    assert main(["run", str(path), "--only", "traces/forward/C"]) == (0 if reaches else 1)
    assert (tmp_path / "work/runs/traces/forward/C/run.json").exists() == reaches
    assert (tmp_path / "work/rejected/traces/forward/C/run.json").exists() != reaches
