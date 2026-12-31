"""Smoke tests on the real solver, about two minutes on two cores. Skipped where openEMS is not installed."""
import signal
import subprocess
import sys
import time
import zipfile

import numpy as np
import pytest

from helpers import ROOT, small_config
from kicad_openems import results
from kicad_openems.cli import main

pytest.importorskip("openEMS")
pytestmark = pytest.mark.solver
RUNS = "work/runs/traces/forward"


@pytest.fixture(scope="module")
def together(tmp_path_factory):
    """All three drivers from one operator build."""
    folder = tmp_path_factory.mktemp("together")
    assert main(["run", str(small_config(folder)), "--archive", str(folder / "archive")]) == 0
    return folder


def test_driven_nets_settle_where_ohms_law_says(together):
    for name, level in (("A", 0.6), ("B", 0.6), ("C", 0.4054)):
        run = results.load(together / RUNS / name)
        assert run.problems() == []
        for port in run.info["ports"]:
            assert run.dc_gain(port["name"]) == pytest.approx(level if port["net"] == name else 0, abs=0.01)


def test_new_runs_are_up_to_date(together, capsys):
    assert main(["check", str(together / "config.yaml")]) == 0
    assert "3 up to date: A, B, C" in capsys.readouterr().out


def test_close_traces_couple_more_than_distant_ones(together):
    """C hears A through the planes. With the edge of the board far away it is a third of B, see test_edges.py; the old metal walls hid it."""
    run = results.load(together / RUNS / "A")
    assert run.peak("B.U2.2") > 2.5 * run.peak("C.U2.3") > 0


def assert_same_signals(a, b):
    """Compare spectra: the two runs are sampled at slightly different moments."""
    f = np.linspace(0, 5e9, 41)
    def spectrum(signal, time):
        return (signal * np.exp(-2j * np.pi * f[:, None] * time)).sum(1)
    for port in a.voltage:
        difference = spectrum(a.voltage[port], a.time) - spectrum(b.voltage[port], b.time)
        assert np.abs(difference).max() < 2e-3 * np.abs(spectrum(a.source, a.time)).max()


def test_one_net_alone_gives_the_run_of_the_whole_group(together, tmp_path):
    assert main(["run", str(small_config(tmp_path)), "--only", "traces/forward/B"]) == 0
    assert [folder.name for folder in (tmp_path / RUNS).iterdir()] == ["B"]
    a, b = results.load(together / RUNS / "B"), results.load(tmp_path / RUNS / "B")
    assert a.info["model_sha256"] == b.info["model_sha256"]
    assert_same_signals(a, b)


def test_sharing_a_build_changes_nothing(together, tmp_path):
    assert main(["run", str(small_config(tmp_path)), "--batch", "1"]) == 0
    for name in "ABC":
        assert_same_signals(results.load(together / RUNS / name), results.load(tmp_path / RUNS / name))


def test_finished_runs_are_archived(together):
    zips = sorted(p.name for p in (together / "archive").iterdir())
    assert zips == [f"traces__forward__{name}.zip" for name in "ABC"]
    assert "traces__forward__A/run.json" in zipfile.ZipFile(together / "archive" / zips[0]).namelist()


def test_interrupted_batch_keeps_finished_runs_and_resumes(tmp_path):
    config = small_config(tmp_path)
    command = [sys.executable, "-m", "kicad_openems", "run", str(config)]
    process = subprocess.Popen(command, cwd=ROOT)
    while not (tmp_path / RUNS / "A/run.json").exists():
        assert process.poll() is None
        time.sleep(0.2)
    process.send_signal(signal.SIGINT)
    assert process.wait(timeout=30) == 1
    before = (tmp_path / RUNS / "A/run.json").stat().st_mtime
    assert main(["run", str(config)]) == 0
    assert (tmp_path / RUNS / "A/run.json").stat().st_mtime == before and (tmp_path / RUNS / "C/run.json").exists()
