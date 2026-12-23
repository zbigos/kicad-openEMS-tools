import math

import pytest

from helpers import EXAMPLE, ROOT
from kicad_openems import board
from kicad_openems.board import arc_points
from kicad_openems.board.sexpr import parse


def test_reads_the_example():
    b = board.load(EXAMPLE / "board.kicad_pcb")
    assert b.nets() == ["A", "B", "C", "GND"]
    assert [layer.name for layer in b.stackup if layer.copper] == ["F.Cu", "In1.Cu", "In2.Cu", "B.Cu"]
    assert b.stackup[1].er == 4.3 and b.stackup[1].loss_tangent == 0.02
    assert b.values["R1"] == "50R" and len(b.pads) == 12
    assert sum(via.net == "C" for via in b.vias) == 2


def test_example_board_is_up_to_date(tmp_path):
    script = tmp_path / "make_board.py"
    script.write_text((EXAMPLE / "make_board.py").read_text())
    exec(compile(script.read_text(), str(script), "exec"), {"__file__": str(script)})
    assert (tmp_path / "board.kicad_pcb").read_text() == (EXAMPLE / "board.kicad_pcb").read_text()


@pytest.mark.parametrize("net", ['(net 1 "A")', '(net "A")'])
def test_net_names_of_old_and_new_kicad(tmp_path, net):
    numbered = net.startswith("(net 1")
    path = tmp_path / "b.kicad_pcb"
    path.write_text(f"""(kicad_pcb {net if numbered else ''}
      (segment (start 0 0) (end 1 0) (width 0.1) (layer "F.Cu") {'(net 1)' if numbered else net})
      (footprint "x" (layer "F.Cu") (at 5 5 90) (property "Reference" "U1") (property "Value" "chip")
        (pad "1" smd rect (at 1 0 90) (size 0.4 0.2) (layers "F.Cu" "F.Mask") {net})
        (pad "" smd rect (at 0 0) (size 1 1) (layers "F.Paste"))))""")
    b = board.load(path)
    assert b.tracks[0].net == b.pads[0].net == "A" and len(b.pads) == 1
    # a footprint turned by 90 degrees: +x in the footprint points up, which is -y on the board
    assert b.pads[0].at == pytest.approx((5, 4))
    xs, ys = zip(*b.pads[0].outline())
    assert max(xs) - min(xs) == pytest.approx(0.2) and max(ys) - min(ys) == pytest.approx(0.4)


@pytest.mark.parametrize("mid, length", [((0, -1), math.pi), ((0, 1), math.pi)])
def test_arcs_go_through_their_middle(mid, length):
    points = arc_points((-1, 0), mid, (1, 0))
    assert points[0] == pytest.approx((-1, 0)) and points[-1] == pytest.approx((1, 0))
    assert min(math.dist(p, mid) for p in points) < 0.02
    assert sum(math.dist(a, b) for a, b in zip(points, points[1:])) == pytest.approx(length, rel=1e-3)


def test_quotes_and_brackets_in_text():
    assert parse(r'(a "b \"c\" (d)" (e))') == ["a", 'b "c" (d)', ["e"]]
    with pytest.raises(ValueError):
        parse("(a (b)")


def test_no_python_file_is_too_long():
    files = [p for p in ROOT.rglob("*.py") if not any(part.startswith(".") for part in p.relative_to(ROOT).parts)]
    assert {str(p): n for p in files if (n := len(p.read_text().splitlines())) > 350} == {}
