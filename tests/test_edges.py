"""The edge of the model: the real board goes on there. On the real solver, about two minutes on two cores."""
import numpy as np
import pytest

from helpers import board_with, config_for, pour, small_config
from kicad_openems import results
from kicad_openems.cli import main
from kicad_openems.model import build

pytestmark = pytest.mark.solver
RUNS = "work/runs/traces/forward"


@pytest.fixture(autouse=True)
def solver():
    pytest.importorskip("openEMS")


def metal_walls(monkeypatch):
    """What the model had before: a box that rings."""
    class Metal:
        def __init__(self, fdtd):
            self.fdtd = fdtd

        def __getattr__(self, name):
            return getattr(self.fdtd, name)

        def SetBoundaryCond(self, _):
            self.fdtd.SetBoundaryCond(["PEC"] * 6)

    assemble = build.assemble
    monkeypatch.setattr(build, "_add_rim", lambda csx, model: None)
    monkeypatch.setattr(build, "assemble", lambda model, drivers, csx, fdtd: assemble(model, drivers, csx, Metal(fdtd)))


def large_board(folder, pulse="{fmax_ghz: 10, time_ns: 2.5}"):
    """The example with 9 mm of real planes around it, and a coarse mesh: about 27 x 23 mm, as large as a DDR3 bus."""
    path = config_for(folder, board_with(folder, *(pour(layer, 0, 60, y0=0, y1=60) for layer in ("In1.Cu", "In2.Cu"))))
    path.write_text(path.read_text().replace("via_clearance_mm: 0.2", "via_clearance_mm: 0.2, margin_mm: 9") + f"pulse: {pulse}\n")
    return path


def simulate(path, *nets):
    """In this process, so that the model can be changed."""
    from kicad_openems import board, config
    from kicad_openems.simulate.jobs import collect, jobs_of
    c = config.load(path)
    b = board.load(c.board)
    job = jobs_of(c, b, [f"traces/forward/{net}" for net in nets])[0]
    model, drivers, folder = job.model(c, b), job.selected(), path.parent / "batch"
    folder.mkdir()
    with pytest.MonkeyPatch.context() as here:
        here.chdir(folder)
        build.build(model, drivers).Run(str(folder), cleanup=False, verbose=0, numThreads=2)
    return job, collect(job, folder, drivers, c.pulse.time_ns)


def test_a_large_board_is_silent_at_the_end(tmp_path):
    job, ((driver, problems),) = simulate(large_board(tmp_path), "C")
    assert problems == []
    assert results.load(job.run_dir(driver)).tail() < 1e-3


def test_with_metal_walls_it_rings_and_is_rejected(tmp_path, monkeypatch):
    """So the test above can fail, and the check of the result notices."""
    metal_walls(monkeypatch)
    _, ((_, problems),) = simulate(large_board(tmp_path), "C")
    assert any("ringing" in problem for problem in problems)


@pytest.fixture(scope="module")
def margins(tmp_path_factory):
    """Peaks at all pads, with the edge 1, 3 and 6 mm away from the traces."""
    out = {}
    for margin in (1, 3, 6):
        folder = tmp_path_factory.mktemp(f"margin{margin}")
        path = small_config(folder, old="via_clearance_mm: 0.2", new=f"via_clearance_mm: 0.2, margin_mm: {margin}")
        assert main(["run", str(path)]) == 0
        runs = {net: results.load(folder / RUNS / net) for net in "ABC"}
        out[margin] = {(net, port): run.peak(port) for net, run in runs.items() for port in run.voltage}
    return out


def test_it_does_not_matter_much_where_the_board_is_cut(margins):
    """The signals and close neighbours: hardly. What only the planes carry, from A to C: the edge makes it larger, never smaller."""
    far = margins[6]
    for key, value in margins[1].items():
        assert value == pytest.approx(far[key], abs=0.01), key
    for margin in (1, 3):
        assert margins[margin]["A", "C.U2.3"] > 0.95 * far["A", "C.U2.3"]
    assert abs(margins[3]["A", "C.U2.3"] / far["A", "C.U2.3"] - 1) < 0.15


def test_it_is_the_same_from_both_ends(margins):
    """Reciprocity: as much from A to C as from C to A. The driving pads have the same resistance."""
    for peaks in margins.values():
        for a, b in (("A.U1.1", "B.U1.2"), ("A.U1.1", "C.U1.3"), ("B.U1.2", "C.U1.3")):
            assert peaks[a[0], b] == pytest.approx(peaks[b[0], a], rel=0.02)


def test_the_rim_is_the_wave_impedance_of_every_layer(tmp_path):
    """Resistance per square, whatever the mesh."""
    from kicad_openems import board, config
    from kicad_openems.model.fingerprint import Recorder
    from kicad_openems.simulate.jobs import jobs_of
    for cell in (0.1, 0.05):
        c = config.load(small_config(tmp_path, old="xy_mm: 0.1", new=f"xy_mm: {cell}"))
        b = board.load(c.board)
        lines: list[str] = []
        build._add_rim(Recorder("csx", lines), jobs_of(c, b)[0].model(c, b))
        sheets = [line for line in lines if line.startswith("csx.AddMaterial")and line.endswith(")")and "AddBox" not in line]
        assert len(sheets) >= 5
        for line in sheets:
            er, kappa = (float(line.split(f"{name}=")[1].split(",")[0].rstrip(")")) for name in ("epsilon", "kappa"))
            assert 1 / (kappa * 2 * cell * 1e-3) == pytest.approx(376.73 / np.sqrt(er), rel=1e-3)
