"""After a change to the board or the config: which runs still hold, and what happens to the others."""
import json
import re
import zipfile

import pytest

from helpers import board_with, config_for, small_config
from kicad_openems import board, config
from kicad_openems.cli import main
from kicad_openems.model.fingerprint import fingerprint
from kicad_openems.simulate import archive, schedule
from kicad_openems.simulate.jobs import jobs_of


def job_of(path):
    c = config.load(path)
    b = board.load(c.board)
    return jobs_of(c, b)[0], c, b


def checksum(path):
    job, c, b = job_of(path)
    return fingerprint(job.model(c, b), job.drivers)


def finish(path, **changes):
    """Pretend that all runs of a config were just simulated."""
    job, c, b = job_of(path)
    for driver in job.drivers:
        folder = job.run_dir(driver)
        folder.mkdir(parents=True)
        (folder / "port_ut_0").write_text("0\t0\n")
        info = dict(job.facts, model_sha256=checksum(path), group=job.group, scenario=job.scenario, driver=driver.name, ports=[]) | changes
        (folder / "run.json").write_text(json.dumps({key: value for key, value in info.items() if value is not None}))
    return job


def info_of(job, name="A"):
    return json.loads((job.folder / name / "run.json").read_text())


@pytest.fixture
def path(tmp_path):
    """A config for a copy of the example's board, which a test can then change."""
    return config_for(tmp_path, board_with(tmp_path), real_planes=False)


def change(path, old, new):
    file = config.load(path).board
    text = file.read_text()
    assert old in text
    file.write_text(text.replace(old, new, 1))


ELSEWHERE = '  (segment (start 80 80) (end 90 80) (width 0.2) (layer "F.Cu") (net 9))\n'


@pytest.mark.parametrize("old, new", [
    ('  (net 4 "C")', '  (net 4 "C")\n  (net 10 "NEW")'),                                     # a net that is not simulated
    ("  (segment ", ELSEWHERE + "  (segment "),                                               # a track somewhere else
    ("  (segment ", ELSEWHERE.replace("80", "22").replace("90", "25") + "  (segment ")])       # one right there: see test_neighbours.py
def test_changes_that_are_not_in_the_model(path, old, new):
    before = checksum(path)
    change(path, old, new)
    assert checksum(path) == before


def test_the_order_in_the_file_does_not_matter(path):
    before = checksum(path)
    file = config.load(path).board
    lines = file.read_text().split("\n")
    tracks = [line for line in lines if line.startswith(("  (segment ", "  (via "))]
    rest = "\n".join(line for line in lines if line not in tracks).rstrip()[:-1]
    file.write_text(rest + "\n".join(reversed(tracks)) + "\n)\n")
    assert len(tracks) > 5 and checksum(path) == before


def test_changes_of_the_board_that_count(path):
    seen = {checksum(path)}
    text = config.load(path).board.read_text()
    er = re.search(r"\(epsilon_r [\d.]+\)", text)[0]
    track = next(line for line in text.split("\n") if line.startswith("  (segment ") and "(net 2)" in line)
    width = re.search(r"\(width [\d.]+\)", track)[0]
    for old, new in ((er, "(epsilon_r 3)"), (track, track.replace(width, "(width 0.35)"))):
        change(path, old, new)
        seen.add(checksum(path))
    assert len(seen) == 3


@pytest.mark.parametrize("old, new, same", [
    ("ohm: 40", "ohm: 34", False), ("pf: 1.5", "pf: 2", False), ("xy_mm: 0.1", "xy_mm: 0.09", False), ("drive: U1", "drive: U2", False),
    ("[A, B, C]", "[A, B]", False), ("mesh:", "pulse: {fmax_ghz: 4}\nmesh:", False), ("mesh:", "fields: true\nmesh:", True),
    ("mesh:", "batch: 1\nwork_dir: other\nmesh:", True)])
def test_changes_of_the_config(tmp_path, old, new, same):
    (tmp_path / "new").mkdir()
    assert (checksum(small_config(tmp_path)) == checksum(small_config(tmp_path / "new", old=old, new=new))) == same


def test_check_accepts_runs_that_still_hold(path, tmp_path, capsys):
    job = finish(path)
    c = config.load(path)
    for driver in job.drivers:
        archive.send(job.run_dir(driver), config.Archive(str(tmp_path / "zips")))
    first = info_of(job)["board_sha256"]
    change(path, "  (segment ", ELSEWHERE + "  (segment ")
    assert main(["check", str(path)]) == 0
    assert "3 up to date: A, B, C" in capsys.readouterr().out
    now = job_of(path)[0].facts["board_sha256"]
    assert now != first and info_of(job)["board_sha256"] == first and info_of(job)["also_boards"] == [now]
    with zipfile.ZipFile(tmp_path / "zips/traces__forward__A.zip") as z:                      # and so does the copy in the archive
        assert json.loads(z.read("traces__forward__A/run.json")) == info_of(job) and z.read("traces__forward__A/port_ut_0") == b"0\t0\n"
    assert main(["check", str(path)]) == 0 and info_of(job)["also_boards"] == [now]            # once is enough
    assert c.work_dir.is_dir() and not (c.work_dir / "outdated").exists()


def test_outdated_runs_are_done_again_and_kept(path, capsys):
    job = finish(path)
    path.write_text(path.read_text().replace("ohm: 40", "ohm: 34"))
    assert main(["check", str(path)]) == 1 and "3 OUTDATED" in capsys.readouterr().out
    assert main(["plan", str(path)]) == 0 and "3 to do, 3 of them because the model has changed" in capsys.readouterr().out
    assert info_of(job)                                          # neither command moves anything
    job, c, b = job_of(path)
    said = []
    schedule.bring_up_to_date(c, b, [job], said.append)
    assert len(job.todo()) == 3 and "outdated  traces/forward [A, B, C]" in said[0]
    kept = sorted((c.work_dir / "outdated/traces/forward").iterdir())
    assert [folder.name.split(".")[0] for folder in kept] == ["A", "B", "C"] and (kept[0] / "port_ut_0").exists()


def test_runs_without_a_checksum_are_left_alone(path, capsys):
    job = finish(path, model_sha256=None)
    assert main(["check", str(path)]) == 1 and "nobody can tell" in capsys.readouterr().out
    job, c, b = job_of(path)
    said = []
    schedule.bring_up_to_date(c, b, [job], said.append)
    assert job.todo() == [] and said[0].startswith("CHECK") and "also_boards" not in info_of(job)


def test_an_archive_out_of_reach_is_tried_again(path, tmp_path, capsys):
    job = finish(path)
    archive.send(job.run_dir(job.drivers[0]), config.Archive(str(tmp_path / "zips")))
    change(path, "  (segment ", ELSEWHERE + "  (segment ")
    (tmp_path / "zips").rename(tmp_path / "gone")
    assert main(["check", str(path)]) == 1 and "archive failed" in capsys.readouterr().out
    assert "also_boards" not in info_of(job, "A") and "also_boards" in info_of(job, "B")
    (tmp_path / "gone").rename(tmp_path / "zips")
    assert main(["check", str(path)]) == 0 and "also_boards" in info_of(job, "A")


def test_the_solver_refuses_a_board_that_changed_meanwhile(path, tmp_path, capsys):
    started_with = checksum(path)
    change(path, "(epsilon_r ", "(epsilon_r 1")
    assert main(["_solve", str(path), "traces/forward", str(tmp_path / "batch"), "1", started_with, "A"]) == 2
    assert "has changed since this was started" in capsys.readouterr().err
