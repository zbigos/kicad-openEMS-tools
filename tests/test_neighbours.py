"""Signals close to a group that are not in it: found, reported everywhere, and never silently accepted."""
import json

import pytest

from helpers import board_with, config_for
from kicad_openems import board, config
from kicad_openems.cli import main
from kicad_openems.model.neighbours import neighbours
from kicad_openems.simulate.jobs import jobs_of
from test_upkeep import change, finish, info_of


@pytest.fixture
def path(tmp_path):
    """The example: A is at y 20.2, B at 20.6 and C at 22 on top, C also on the bottom. There are planes on In1 and In2."""
    return config_for(tmp_path, board_with(tmp_path), real_planes=False)


def track(y, layer="F.Cu", x0=21, x1=26, net=9, width=0.2):
    return f'  (segment (start {x0} {y}) (end {x1} {y}) (width {width}) (layer "{layer}") (net {net}))\n'


def add(path, *tracks):
    change(path, "  (segment ", "".join(tracks) + "  (segment ")


def settings(path, text):
    path.write_text(path.read_text() + text + "\n")


def found(path):
    c = config.load(path)
    b = board.load(c.board)
    job = jobs_of(c, b)[0]
    return neighbours(job.model(c, b))


def test_the_example_has_none(path):
    assert found(path) == []


def test_a_track_next_to_the_group(path):
    width = next(t.width for t in board.load(config.load(path).board).tracks if t.net == "B")
    add(path, track(20.95))
    one, = found(path)
    assert (one.net, one.next_to, one.layer) == ("+1V5", "B", "F.Cu")
    assert one.gap_mm == pytest.approx(0.35 - 0.1 - width / 2, abs=0.005) and one.length_mm == pytest.approx(5, abs=0.1)


@pytest.mark.parametrize("tracks", [
    [track(21.3, width=0.1)], [track(20.95, x1=21.6)], [track(20.95, layer="B.Cu", x0=20.2, x1=21.7)], [track(20.95, net=1)]],
    ids=["too far", "too short", "behind the planes", "ground"])
def test_what_does_not_count(path, tracks):
    add(path, *tracks)
    assert found(path) == []


def test_pieces_of_a_net_add_up(path):
    add(path, track(20.95, x1=21.6), track(20.95, x0=23, x1=23.7))
    assert found(path)[0].length_mm == pytest.approx(1.3, abs=0.1)


def test_layers_without_a_plane_in_between(path):
    """Right below B, with only dielectric between them once In1 is no plane."""
    add(path, track(20.6, layer="In1.Cu"))
    assert found(path) == []
    path.write_text(path.read_text().replace("planes: [In1.Cu, In2.Cu]", "planes: [In2.Cu]"))
    one, = found(path)
    assert one.layer == "In1.Cu" and one.next_to == "B" and 0.05 < one.gap_mm < 0.4


def test_limits_and_exceptions(path):
    add(path, track(21.3, width=0.1))
    settings(path, "neighbours: {gap_mm: 1}")
    assert len(found(path)) == 1
    path.write_text(path.read_text().replace("{gap_mm: 1}", "{gap_mm: 1, ignore: '.*1V5'}"))
    assert found(path) == []
    path.write_text(path.read_text().replace("'.*1V5'", "'('"))
    with pytest.raises(ValueError, match="neighbours.ignore"):
        config.load(path)


def test_a_net_that_moves_next_to_finished_runs(path, capsys):
    """The runs are the same as ever, but no longer all there is to know. That must not pass for up to date."""
    job = finish(path, not_simulated=[])
    assert main(["check", str(path)]) == 0
    add(path, track(20.95))
    capsys.readouterr()
    assert main(["check", str(path)]) == 1
    said = capsys.readouterr().out
    assert "3 up to date" in said and "WARNING: +1V5 runs 5.0 mm next to B on F.Cu" in said
    assert [one["net"] for one in info_of(job)["not_simulated"]] == ["+1V5"] and len(info_of(job)["also_boards"]) == 1
    assert main(["plan", str(path)]) == 0 and "WARNING: +1V5 runs" in capsys.readouterr().out
    settings(path, "neighbours: {ignore: '.*1V5'}")
    assert main(["check", str(path)]) == 0 and info_of(job)["not_simulated"] == []


def test_adding_it_to_the_group_repeats_the_group(path, capsys):
    finish(path)
    path.write_text(path.read_text().replace("nets: [A, B, C]", "nets: [A, B]"))
    assert main(["check", str(path)]) == 1 and "2 OUTDATED" in capsys.readouterr().out


def test_what_is_written_is_plain_json(path):
    add(path, track(20.95))
    job = finish(path)
    main(["check", str(path)])
    one, = json.loads((job.folder / "A/run.json").read_text())["not_simulated"]
    assert set(one) == {"net", "next_to", "layer", "gap_mm", "length_mm"}
