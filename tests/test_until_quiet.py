"""pulse.max_ns: every driver in a simulation of its own, which goes on until it is quiet. Made-up probe files, then the real solver."""
import math

import numpy as np
import pytest

from helpers import small_config
from kicad_openems import board, config, results
from kicad_openems.simulate import schedule
from kicad_openems.simulate.jobs import jobs_of
from test_runs import write_probes
from test_textbook import LOSS, modes_of, simulate  # noqa: F401  (a fixture)
from reference import step_of_run, waveforms


class Process:
    stopped, returncode, code = False, -15, None

    def poll(self):
        return self.code

    def terminate(self):
        self.stopped = True


class Bench:
    """One batch with a made-up solver: `until(ns)` is what the scheduler sees once it has got so far."""

    def __init__(self, folder, max_ns=10):
        self.config = config.load(self._file(folder, max_ns))
        self.job = jobs_of(self.config, board.load(self.config.board))[0]
        self.batch, *self.others = schedule.batches_of(self.config, [self.job])
        self.batch.folder.mkdir(parents=True)
        self.item = schedule.Running(self.batch, Process(), (self.batch.folder / "solver.log").open("wb"), 0.0, solving_since=0.0)
        self.said = []
        self.driver = self.batch.drivers[0]

    @staticmethod
    def _file(folder, max_ns):
        path = small_config(folder)
        path.write_text(path.read_text() + f"pulse: {{time_ns: 2.5, max_ns: {max_ns}}}\n")
        return path

    def until(self, ns, extra=lambda t: 0.0, **more):
        write_probes(self.job, self.batch.folder, until_ns=ns, **more)
        for file in self.batch.folder.glob("port_*"):             # the last, unfinished line: later than any of this
            file.write_text(file.read_text().replace("7.1e-9\t0.", "9e-7\t0."))
        number = next(k for k, port in enumerate(self.job.ports) if port.net == self.driver.name and not port.drives)
        file = self.batch.folder / f"port_ut_{number}"
        head, *rows = file.read_text().splitlines()[1:-1]
        pairs = [row.split() for row in rows]
        file.write_text("% header\n" + head + "\n" + "".join(f"{t}\t{float(v) + extra(float(t)):.6g}\n" for t, v in pairs) + "9e-7\t0.")
        schedule._collect(self.config, self.item, self.said.append)
        return self.job.is_done(self.driver)


def ring(start, decay_ns, ghz=5.1):
    return lambda t: start * math.exp(-t / (decay_ns * 1e-9)) * math.cos(2 * math.pi * ghz * 1e9 * t)


def test_every_driver_gets_its_own_simulation(tmp_path):
    bench = Bench(tmp_path)
    assert [len(batch.drivers) for batch in [bench.batch, *bench.others]] == [1, 1, 1]


def test_a_quiet_run_ends_at_the_shortest_time(tmp_path):
    bench = Bench(tmp_path)
    assert not bench.until(2.3) and not bench.item.process.stopped
    assert bench.until(2.5) and bench.item.process.stopped
    assert schedule._finish(bench.item, bench.said.append) is True


def test_a_ringing_run_goes_on_until_it_is_quiet(tmp_path):
    """1 % that dies as exp(-t / 1.5 ns) is under 0.1 % after 3.45 ns. It has to stay there for 0.5 ns."""
    bench = Bench(tmp_path)
    done = [ns for ns in np.arange(2.5, 6, 0.1).round(1) if bench.until(ns, ring(0.01, 1.5))]
    assert 3.45 + 0.5 - 0.1 <= done[0] <= 3.45 + 0.5 + 0.5 + 0.1
    run = results.load(bench.job.run_dir(bench.driver))
    assert run.problems() == [] and run.info["time_ns"] == pytest.approx(done[0], abs=0.02)
    assert any("going on" in line for line in bench.said) and not bench.item.rejected


def test_one_that_never_gets_quiet_is_rejected_at_the_longest_time(tmp_path):
    bench = Bench(tmp_path, max_ns=6)
    for ns in (2.5, 4, 5.9):
        assert not bench.until(ns, ring(0.02, 1e6)) and not bench.item.rejected
    bench.item.process.code = 0                                  # the solver ends by itself, with the last sample well before 6 ns
    assert not bench.until(5.93, ring(0.02, 1e6)) and bench.item.rejected
    assert results.load(bench.job.rejected_dir(bench.driver)).info["time_ns"] == pytest.approx(5.93, abs=0.02)
    assert schedule._finish(bench.item, bench.said.append) is False


def test_two_tones_that_cancel_for_a_moment_do_not_look_quiet(tmp_path):
    """5.0 and 5.5 GHz cancel every 2 ns, here at 3 ns."""
    bench = Bench(tmp_path)

    def beat(t):
        return 0.003 * (math.cos(1e10 * math.pi * t) + math.cos(1.1e10 * math.pi * t))
    assert not any(bench.until(ns, beat) for ns in np.arange(2.5, 7, 0.1).round(1))


@pytest.mark.parametrize("wrong", [dict(broken=True), dict(extra=lambda t: math.nan if t > 2e-9 else 0.0)])
def test_what_no_time_will_mend_is_rejected_at_once(tmp_path, wrong):
    bench = Bench(tmp_path)
    assert not bench.until(2.5, **wrong) and bench.item.rejected


def test_a_wrong_level_counts_only_once_it_is_quiet(tmp_path):
    """While it rings, the average is not where it will settle."""
    bench = Bench(tmp_path)
    assert not bench.until(2.5, lambda t: 0.2 if 2e-9 < t < 2.5e-9 else 0.0) and not bench.item.rejected
    assert not bench.until(6, broken=True) and bench.item.rejected


def test_a_solver_that_dies_is_a_failure_and_not_a_result(tmp_path):
    bench = Bench(tmp_path)
    bench.item.process.code = -9
    assert not bench.until(4, ring(0.02, 1e6)) and not bench.item.rejected
    assert schedule._finish(bench.item, bench.said.append) is False and "FAILED" in bench.said[-1]


def test_late_in_a_long_run_the_whole_end_has_to_be_quiet(tmp_path):
    """After 40 ns, the end that a result is judged by is 2 ns. A run that passes here must not be rejected there."""
    bench = Bench(tmp_path, max_ns=60)
    done = [ns for ns in np.arange(36, 48, 0.5) if bench.until(ns, ring(0.01, 16))]
    assert done and not bench.item.rejected and results.load(bench.job.run_dir(bench.driver)).problems() == []


@pytest.mark.parametrize("extra", ["pulse: {time_ns: 5, max_ns: 4}\n", "pulse: {max_ns: 9}\nfields: true\n"])
def test_settings_that_make_no_sense(tmp_path, extra):
    path = small_config(tmp_path)
    path.write_text(path.read_text() + extra)
    with pytest.raises(ValueError, match="max_ns"):
        config.load(path)


@pytest.mark.solver
@pytest.mark.parametrize("longest", [1.1, 1.73, 2.9])
def test_the_solver_reaches_the_end_still_ringing(simulate, longest):  # noqa: F811
    """REJECTED, not FAILED: whoever repeats failures would pay for the same answer again and again."""
    code, run = simulate("line30", "LINE30", (17, 0), (10000, 1.3), 1.1, pulse=dict(max_ns=longest))
    assert code == 1 and "ringing" in " ".join(run.problems()) and run.info["time_ns"] == pytest.approx(longest, rel=0.03)


@pytest.mark.solver
def test_the_solver_goes_on_and_matches_the_line_equations(simulate, monkeypatch):  # noqa: F811
    """17 ohm into a line with an open end: half of the wave comes back every 0.36 ns, so 2.5 ns are too short."""
    near, far = (17, 0), (10000, 1.3)
    assert simulate("line30", "LINE30", near, far, 2.5)[0] == 1
    code, run = simulate("line30", "LINE30", near, far, 2.5, pulse=dict(max_ns=40))
    end = run.time[-1]
    assert code == 0 and run.problems() == [] and 3 < run.info["time_ns"] < 10
    time, book = waveforms(modes_of("line30", monkeypatch), 30, [(17, 0)], [(10000, 1.3e-12)], 180, LOSS, end)
    seen_at, seen = step_of_run(run, 180)
    swing = max(np.abs(values).max() for values in book.values())
    for port in run.info["ports"]:
        off = np.abs(np.interp(time, seen_at, seen[port["name"]]) - book[0 if port["excite"] else 1, 0])[time < 0.98 * end].max()
        print(f"{port['name']}: {run.info['time_ns']:.1f} ns, off by {off / swing:.1%} of the swing")
        assert off < 0.05 * swing
    # and it is the simulation that a fixed time would have given, sample for sample
    code, fixed = simulate("line30", "LINE30", near, far, 10)
    assert code == 0 and fixed.time[-1] > end
    for name, volts in run.voltage.items():
        assert np.array_equal(volts, fixed.voltage[name][:len(volts)])
