"""Splitting a batch into runs, reading them back, and archiving. Uses made-up probe files instead of a solver."""
import math
import zipfile

import pytest

from helpers import fake_run, small_config
from kicad_openems import board, config, results
from kicad_openems.config import Archive
from kicad_openems.simulate import archive, schedule
from kicad_openems.simulate.jobs import collect, jobs_of, read_probe


def pulse(t, delay):
    return math.exp(-((t - delay - 0.5e-9) / 1e-10) ** 2)


def write_probes(job, folder, until_ns, broken=False):
    """Every driver in turn sends a pulse; all pads of its net settle at the divider of its resistors."""
    folder.mkdir(parents=True, exist_ok=True)
    times = [k * 1e-11 for k in range(int(until_ns * 100) + 1)]
    for number, port in enumerate(job.ports):
        turn = next(i for i, driver in enumerate(job.drivers) if port.net in driver.signs)
        others = sum(1 / p.load.ohm for p in job.ports if p.net == port.net and not p.drives)
        level = 0 if broken else 1 / (1 + 40 * others)
        volts = [level * pulse(t, turn * 2.5e-9) for t in times]
        amps = [(1 - level) / 40 * pulse(t, turn * 2.5e-9) if port.drives else 0 for t in times]
        for kind, values in (("ut", volts), ("it", amps)):
            rows = "".join(f"{t:.6g}\t{v:.6g}\n" for t, v in zip(times, values))
            (folder / f"port_{kind}_{number}").write_text("% header\n% t/s\tvalue\n" + rows + "7.1e-9\t0.")


@pytest.fixture
def job(tmp_path):
    c = config.load(small_config(tmp_path))
    return jobs_of(c, board.load(c.board))[0]


def test_a_batch_is_split_while_it_is_still_running(job, tmp_path):
    write_probes(job, tmp_path / "batch", until_ns=6)
    assert [d.name for d in collect(job, tmp_path / "batch", job.drivers, 2.5)] == ["A", "B"]
    assert [d.name for d in job.todo()] == ["C"]
    write_probes(job, tmp_path / "batch", until_ns=7.5)
    assert [d.name for d in collect(job, tmp_path / "batch", job.drivers, 2.5)] == ["C"]
    for driver, level in zip(job.drivers, (0.6, 0.6, 0.4054)):
        run = results.load(job.run_dir(driver))
        assert run.time[0] == 0 and run.time[-1] < 2.5e-9 + 1e-15
        assert run.expected_dc() == pytest.approx(level, abs=1e-3)
        assert run.dc_gain(f"{driver.name}.U2.{'ABC'.index(driver.name) + 1}") == pytest.approx(level, abs=1e-3)
        assert run.problems() == []


def test_a_shorted_net_is_reported(job, tmp_path):
    write_probes(job, tmp_path / "batch", until_ns=7.5, broken=True)
    collect(job, tmp_path / "batch", job.drivers, 2.5)
    assert "shorted" in results.load(job.run_dir(job.drivers[0])).problems()[0]


def test_half_written_last_line_is_ignored(tmp_path):
    (tmp_path / "p").write_text("% x\n0\t1\n1e-12\t2\n2e-1")
    assert read_probe(tmp_path / "p").tolist() == [[0, 1], [1e-12, 2]]


def test_batch_sizes(tmp_path):
    c = config.load(small_config(tmp_path))
    jobs = jobs_of(c, board.load(c.board))
    for size, expected in ((0, [3]), (1, [1, 1, 1]), (2, [2, 1])):
        c.batch = size
        assert [len(batch.drivers) for batch in schedule.batches_of(c, jobs)] == expected


def test_archive_moves_a_zip_and_can_clean_up(tmp_path):
    run, target = fake_run(tmp_path / "run"), tmp_path / "far" / "away"
    path = archive.send(run, Archive(str(target), remove_local=True))
    assert path == target / "g__s__A.zip" and [p.name for p in target.iterdir()] == [path.name]
    assert zipfile.ZipFile(path).namelist() == ["g__s__A/port_ut_0", "g__s__A/run.json"]
    assert sorted(p.name for p in run.iterdir()) == ["archived", "run.json"]        # still counts as done
    assert archive.send(run, Archive(str(target))) is None                          # only once


def test_unreachable_archive_keeps_the_run_for_later(tmp_path):
    c = config.load(small_config(tmp_path))
    job = jobs_of(c, board.load(c.board))[0]
    run = fake_run(job.run_dir(job.drivers[0]))
    (tmp_path / "file").write_text("in the way")
    c.archive = Archive(str(tmp_path / "file" / "dir"), remove_local=True)
    said = []
    assert not schedule.send_finished(c, [job], said.append)
    assert "archive failed" in said[0] and (run / "port_ut_0").exists()
    c.archive.dir = str(tmp_path / "ok")
    assert schedule.send_finished(c, [job], said.append) and (tmp_path / "ok" / "g__s__A.zip").exists()
