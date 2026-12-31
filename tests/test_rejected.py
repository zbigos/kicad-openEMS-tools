"""Runs that must not be used never become results, and nothing is simulated on top of them. Made-up probe files."""
import math

import pytest

from helpers import small_config
from kicad_openems import board, config, results
from kicad_openems.simulate import schedule
from kicad_openems.simulate.jobs import collect, jobs_of
from test_runs import write_probes


@pytest.fixture
def job(tmp_path):
    c = config.load(small_config(tmp_path))
    return jobs_of(c, board.load(c.board))[0]


def add(folder, probe, extra):
    """Something on top of a probe: extra(seconds) in volts."""
    file = folder / f"port_ut_{probe}"
    lines = file.read_text().splitlines()
    rows = [line.split() for line in lines[2:-1]]
    file.write_text("\n".join(lines[:2] + [f"{t}\t{float(v) + extra(float(t)):.6g}" for t, v in rows] + ["7.6e-9\t0."]))


def test_a_shorted_net_is_rejected(job, tmp_path):
    write_probes(job, tmp_path / "batch", until_ns=7.5, broken=True)
    (driver, problems), = collect(job, tmp_path / "batch", job.drivers, 2.5)
    assert driver.name == "A" and "shorted" in problems[0]


@pytest.mark.parametrize("left, good", [(0.0005, True), (0.002, False), (0.04, False), (math.nan, False)])
def test_ringing_at_the_end_is_rejected(job, tmp_path, left, good):
    write_probes(job, tmp_path / "batch", until_ns=2.5)
    add(tmp_path / "batch", 3, lambda t: left * math.cos(2 * math.pi * 4.5e9 * t) if t > 2e-9 else 0.0)
    (driver, problems), = collect(job, tmp_path / "batch", job.drivers, 2.5)
    assert (problems == []) == good == job.is_done(driver)
    assert good or "ringing" in problems[0]


def test_nothing_after_a_bad_run_counts(job, tmp_path):
    """B rings. C would have what is left of it, however good it looks."""
    write_probes(job, tmp_path / "batch", until_ns=7.5)
    add(tmp_path / "batch", 5, lambda t: 0.03 * math.sin(3e10 * t) if 4e-9 < t < 5e-9 else 0.0)
    assert [(driver.name, bool(wrong)) for driver, wrong in collect(job, tmp_path / "batch", job.drivers, 2.5)] == [("A", False), ("B", True)]
    assert [driver.name for driver in job.todo()] == ["B", "C"]
    assert sorted(path.parent.name for path in (tmp_path / "work/runs").rglob("run.json")) == ["A"]
    assert "ringing" in results.load(job.rejected_dir(job.drivers[1])).problems()[0]             # to look at


def test_a_bad_run_that_works_the_next_time_is_a_result(job, tmp_path):
    write_probes(job, tmp_path / "bad", until_ns=2.5, broken=True)
    collect(job, tmp_path / "bad", job.drivers, 2.5)
    write_probes(job, tmp_path / "good", until_ns=2.5)
    collect(job, tmp_path / "good", job.drivers, 2.5)
    assert job.is_done(job.drivers[0]) and not job.rejected_dir(job.drivers[0]).exists()


def test_the_solver_is_stopped_and_the_command_fails(job, tmp_path):
    class Process:
        stopped, returncode = False, -15

        def terminate(self):
            self.stopped = True

    c, said = config.load(tmp_path / "config.yaml"), []
    batch = schedule.Batch(job, job.drivers, tmp_path / "batch")
    write_probes(job, batch.folder, until_ns=7.5, broken=True)
    item = schedule.Running(batch, Process(), (batch.folder / "solver.log").open("wb"), 0.0, solving_since=0.0)
    schedule._collect(c, item, said.append)
    schedule._collect(c, item, said.append)
    assert item.process.stopped and sum("REJECTED" in line for line in said) == 1
    assert schedule._finish(item, said.append) is False


def test_a_run_may_end_between_two_probes(job, tmp_path):
    write_probes(job, tmp_path / "batch", until_ns=2.5)
    collect(job, tmp_path / "batch", job.drivers, 2.5)
    folder = job.run_dir(job.drivers[0])
    for rows, fine in ((1, True), (5, False)):
        file = folder / "port_ut_2"
        file.write_text("".join(file.read_text().splitlines(keepends=True)[:-rows]))
        if fine:
            assert len({len(values) for values in results.load(folder).voltage.values()}) == 1
        else:
            with pytest.raises(ValueError, match="stop early"):
                results.load(folder)


def test_a_film_that_rings_is_kept(job, tmp_path):
    """It is for looking at. Its length is chosen for that, too."""
    write_probes(job, tmp_path / "batch", until_ns=5)
    add(tmp_path / "batch", 3, lambda t: 0.02 * math.cos(3e10 * t) if 2e-9 < t < 2.5e-9 else 0.0)
    done = collect(job, tmp_path / "batch", job.drivers, 2.5, strict=False)
    assert [driver.name for driver, _ in done] == ["A", "B"] and "ringing" in done[0][1][0]
    assert job.is_done(job.drivers[0]) and job.is_done(job.drivers[1])


def test_a_quiet_net_may_ring_but_not_into_the_next_run(tmp_path):
    """C is only listened to, and rings on. A counts. B would start on top of it, so it gets a simulation of its own."""
    path = small_config(tmp_path, old="nets: [A, B, C]", new="nets: [A, B]\n    quiet: [C]")
    c = config.load(path)
    job = jobs_of(c, board.load(c.board))[0]
    folder = tmp_path / "batch"
    folder.mkdir()
    loud = next(number for number, port in enumerate(job.ports) if port.net == "C")
    everything = job.ports
    job.ports = [port for port in everything if port.net != "C"]
    write_probes(job, folder, until_ns=5)
    job.ports = everything
    kept = {number: [(folder / f"port_{kind}_{k}").read_text() for kind in ("ut", "it")]
            for k, number in enumerate(n for n, port in enumerate(everything) if port.net != "C")}
    silence = "% header\n% t/s\tvalue\n" + "".join(f"{k * 1e-11:.6g}\t0\n" for k in range(501)) + "7e-9\t0."
    for number in range(len(everything)):
        for kind, text in zip(("ut", "it"), kept.get(number, [silence, silence])):
            (folder / f"port_{kind}_{number}").write_text(text)
    add(folder, loud, lambda t: 0.01 * math.cos(1.7e10 * t) if t > 1e-9 else 0.0)

    class Process:
        stopped, returncode = False, -15

        def terminate(self):
            self.stopped = True

    said: list[str] = []
    item = schedule.Running(schedule.Batch(job, job.drivers, folder), Process(), (folder / "solver.log").open("wb"), 0.0, solving_since=0.0)
    schedule._collect(c, item, said.append)
    assert item.process.stopped and not item.rejected and any("from silence" in line for line in said)
    assert [driver.name for driver in job.todo()] == ["B"] and results.load(job.run_dir(job.drivers[0])).problems() == []
    assert [driver.name for driver in schedule._rest(item)[0].drivers] == ["B"]
