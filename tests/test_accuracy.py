"""Copper on the mesh, and the example whose answer is in the textbook."""
import shutil

import numpy as np
import pytest

from helpers import EXAMPLE, ROOT, small_config
from kicad_openems import board
from kicad_openems.board import Layer
from kicad_openems.board.stackup import Stackup
from kicad_openems.cli import main
from kicad_openems.config import load as load_config
from kicad_openems.model.copper import touching, traces
from kicad_openems.model.geometry import Grid, boxes, raster, strip
from kicad_openems.simulate.jobs import jobs_of

IMPEDANCE = ROOT / "examples/impedance"


def edges(nodes):
    """Mesh edges with both ends in the copper."""
    along_x = {(x, y, "x") for y, x in zip(*np.nonzero(nodes[:, 1:] & nodes[:, :-1]))}
    return along_x | {(x, y, "y") for y, x in zip(*np.nonzero(nodes[1:] & nodes[:-1]))}


def test_boxes_hold_exactly_the_edges_inside_the_copper():
    rng = np.random.default_rng(1)
    for density in (0.3, 0.6, 0.9):
        nodes = rng.random((30, 40)) < density
        held = set()
        for x0, x1, y0, y1 in boxes(nodes):
            held |= {(x, y, "x") for x in range(x0, x1) for y in range(y0, y1 + 1)}
            held |= {(x, y, "y") for x in range(x0, x1 + 1) for y in range(y0, y1)}
        assert held == edges(nodes)


def test_a_width_that_fits_is_as_many_cells_wherever_it_lies():
    lines = np.arange(0, 3, 0.05)
    grid = Grid(lines, lines, np.zeros(1))
    for shift in np.linspace(0, 0.05, 11):
        nodes = raster(strip((0.5, 1 + shift), (2.5, 1 + shift), 0.2), grid)
        assert set(nodes.sum(0)[15:45]) == {4}


def test_example_boards_are_up_to_date(tmp_path):
    script = tmp_path / "make_board.py"
    script.write_text((IMPEDANCE / "make_board.py").read_text())
    exec(compile(script.read_text(), str(script), "exec"), {"__file__": str(script), "__name__": "__main__"})
    assert (tmp_path / "board.kicad_pcb").read_text() == (IMPEDANCE / "board.kicad_pcb").read_text()


def test_thickness_makes_a_trace_act_wider():
    layers = [Layer("F.Cu", True, 0.035), Layer("d", False, 0.2, 4.3), Layer("B.Cu", True, 0.035)]
    assert Stackup(layers, ["B.Cu"]).widening("F.Cu") == pytest.approx(0.0383, abs=1e-4)
    layers[0].thickness = 0
    assert Stackup(layers, ["B.Cu"]).widening("F.Cu") == 0


def test_plan_suggests_a_mesh_that_fits(tmp_path, capsys):
    assert main(["plan", str(small_config(tmp_path))]) == 0
    assert "2.3 cells wide; xy_mm 0.0772 would make it 3" in capsys.readouterr().out
    assert main(["plan", str(EXAMPLE / "config.yaml")]) == 0
    assert "3.0 cells wide, which fits" in capsys.readouterr().out


def test_nets_that_share_a_node_are_reported(tmp_path):
    config = load_config(small_config(tmp_path))
    b = board.load(config.board)
    model = jobs_of(config, b)[0].model(config, b)
    sheets = traces(b, model.stackup, model.grid, model.region, lambda net: net in "ABC" and net != "")
    assert touching(sheets) == []
    sheets["B", "F.Cu"] |= sheets["A", "F.Cu"]
    assert touching(sheets) == ["A and B on F.Cu"]


def test_field_cells_larger_than_the_board_stop_before_the_run(tmp_path, capsys):
    path = small_config(tmp_path)
    path.write_text("fields: true\nfield_cells: 500\n" + path.read_text())
    assert main(["plan", str(path)]) == 2
    assert "field_cells 500 is more than" in capsys.readouterr().err


def test_textbook_pair_far_apart_is_two_single_traces(monkeypatch):
    monkeypatch.syspath_prepend(IMPEDANCE)
    textbook = pytest.importorskip("textbook")
    single = textbook.microstrip(0.36, 0.2, 0.035, 4.3)
    for mode in textbook.microstrip_pair(0.36, 4.0, 0.2, 0.035, 4.3):
        assert mode == pytest.approx(single, rel=0.01)


@pytest.mark.solver
def test_traces_match_the_textbook(tmp_path, monkeypatch):
    """One on the top layer, one between two planes, and a pair."""
    pytest.importorskip("openEMS")
    for name in ("config.yaml", "board.kicad_pcb"):
        shutil.copy(IMPEDANCE / name, tmp_path)
    assert main(["run", str(tmp_path / "config.yaml")]) == 0
    monkeypatch.syspath_prepend(IMPEDANCE)
    check = pytest.importorskip("check")
    got, book = check.simulated(tmp_path / "work/runs"), check.expected()
    for name, (impedance, er_eff) in book.items():
        assert got[name][0] == pytest.approx(impedance, rel=0.05), name
        assert got[name][1] == pytest.approx(er_eff, rel=0.03), name
    pair = "pair, even", "pair, odd"
    assert check.coupling(*(got[mode] for mode in pair)) == pytest.approx(check.coupling(*(book[mode] for mode in pair)), rel=0.1)
