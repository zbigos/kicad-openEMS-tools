"""From a config to ports, model size and complaints. None of this needs openEMS."""
import re

import pytest

from helpers import EXAMPLE, ROOT, board_with, config_for, small_config
from kicad_openems import board, config
from kicad_openems.board import Layer
from kicad_openems.cli import main
from kicad_openems.model.nets import parse_ohms
from kicad_openems.simulate.jobs import jobs_of
from kicad_openems.board.stackup import Stackup


def load(path):
    c = config.load(path)
    b = board.load(c.board)
    return c, b, jobs_of(c, b)


def test_example_ports_and_loads():
    c, b, jobs = load(EXAMPLE / "config.yaml")
    assert [job.name for job in jobs] == ["traces/forward", "traces/backward"]
    ports = {port.name: port for port in jobs[0].ports}
    assert ports["A.U1.1"].drives and not ports["A.U2.1"].drives
    assert ports["C.R1.1"].load.ohm == 50                  # worked out from the resistor's value
    model = jobs[0].model(c, b)
    assert model.warnings() == [] and model.stackup.nearest_plane(0) == "In1.Cu"


def test_pairs_drive_in_opposite_directions(tmp_path):
    _, _, jobs = load(small_config(tmp_path, old="nets: [A, B, C]", new="nets: [C]\n    pairs: {AB: [A, B]}"))
    assert [(d.name, d.signs) for d in jobs[0].drivers] == [("C", {"C": 1}), ("AB", {"A": 1, "B": -1})]


def test_single_nets_are_run_in_the_model_of_the_whole_group(tmp_path):
    c, b, [everything] = load(small_config(tmp_path))
    [job] = jobs_of(c, b, ["traces/forward/A", "traces/forward/C"])
    assert [driver.name for driver in job.todo()] == ["A", "C"]
    assert job.ports == everything.ports and job.drivers == everything.drivers
    with pytest.raises(ValueError, match="nothing matches .'traces/forward/Z'"):
        jobs_of(c, b, ["traces/forward/A", "traces/forward/Z"])


@pytest.mark.parametrize("old, new, message", [
    ("nets: [A, B, C]", "nets: [A, Z]", "'Z': not on the board"),
    ("nets: [A, B, C]", "nets_regex: Q.*", "no net matches"),
    ("nets: [A, B, C]", "net: [A]", "unknown key"),
    ("drive: U1", "drive: U9", "driving part U9"),
    ("ohm: 40", "ohm: 0", "above 0"),
    ("U2: {ohm: 60, pf: 1.5}", "U3: {ohm: 1}", "no load for U2"),
    ("planes: [In1.Cu, In2.Cu]", "planes: [In7.Cu]", "no copper layer"),
    ("ac_ground: GND", "ac_ground: '('", "regular expression"),
    ("ac_ground: GND", "ac_ground: VSS", "no load for R1"),
    ("via_clearance_mm: 0.2", "via_clearance_mm: 0.1", "short to the planes"),
])
def test_bad_configs_say_what_is_wrong(tmp_path, capsys, old, new, message):
    assert main(["plan", str(small_config(tmp_path, old=old, new=new))]) == 2
    assert message in capsys.readouterr().err


def test_coarse_mesh_and_short_time_are_flagged(tmp_path, capsys):
    path = small_config(tmp_path, old="mesh: {xy_mm: 0.1, via", new="pulse: {time_ns: 1}\nmesh: {xy_mm: 0.13, via")
    assert main(["plan", str(path)]) == 0
    out = capsys.readouterr().out
    assert "may break up" in out and "is short for a pulse" in out


def test_a_part_without_ground_is_found_before_running(tmp_path, capsys):
    board = board_with(tmp_path, edit=lambda text: re.sub(r'(at 0\.8 .*)\(net 1 "GND"\)', r"\1", text))
    assert main(["plan", str(config_for(tmp_path, board, real_planes=False))]) == 2
    assert "U2: no ground pad" in capsys.readouterr().err


@pytest.mark.parametrize("text, ohms", [
    ("39R", 39), ("39", 39), ("10k", 10e3), ("4k7", 4700), ("0R5", 0.5), ("39 1%", 39), ("1M", 1e6),
    ("YC124-JR-0739RL (4x 39R 5%, 4x0402)", 39), ("MT41K512M8", None), ("", None), ("100n", None)])
def test_resistor_values(text, ohms):
    assert parse_ohms(text) == ohms


def test_stacked_dielectrics_are_combined():
    layers = [Layer("F.Cu", True, 0.035), Layer("a", False, 0.1, 4), Layer("b", False, 0.1, 2), Layer("B.Cu", True, 0.035)]
    slab = Stackup(layers, ["B.Cu"]).slabs[0]
    assert slab.er == pytest.approx(8 / 3) and slab.top - slab.bottom == pytest.approx(0.2)


def test_run_json_is_documented(tmp_path):
    job = load(small_config(tmp_path))[2][0]
    assert job.facts["fmax_ghz"] == 5 and job.facts["board"] == "board.kicad_pcb" and len(job.facts["board_sha256"]) == 64
    docs = (ROOT / "docs/output.md").read_text()
    for key in (*job.facts, "model_sha256", "also_boards", "not_simulated", "group", "scenario", "driver", "time_ns", "ports"):
        assert f"| `{key}` |" in docs


def test_quiet_nets_are_in_the_model_but_not_driven(tmp_path):
    _, _, [job] = load(small_config(tmp_path, old="nets: [A, B, C]", new="nets: [A, C]\n    quiet: [B]"))
    assert [driver.name for driver in job.drivers] == ["A", "C"]
    assert {port.name: port.drives for port in job.ports}["B.U1.2"] is False
    with pytest.raises(ValueError, match="quiet, and in nets"):
        load(small_config(tmp_path, old="nets: [A, B, C]", new="nets: [A, B, C]\n    quiet: [B]"))


def test_a_part_can_look_different_on_some_nets(tmp_path):
    _, _, [job] = load(small_config(tmp_path, old="U2: {ohm: 60, pf: 1.5}}", new="U2: {ohm: 60, pf: 1.5}}, net_loads: {'[BZ]': {U2: {ohm: 9000}}}"))
    ohms = {port.net: port.load.ohm for port in job.ports if port.pad.ref == "U2"}
    assert ohms == {"A": 60, "B": 9000, "C": 60}
