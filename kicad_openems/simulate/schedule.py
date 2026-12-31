"""Run batches as separate processes, collect every run as soon as it is complete, and archive it."""
import re
import shutil
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import IO

from ..board import Board
from ..config import Config
from ..model.nets import Driver
from ..results import fields
from . import archive, upkeep
from .jobs import Job, collect, last_time, ring_down, still_rings

POLL_SECONDS = 1.0
Say = Callable[[str], None]


@dataclass
class Batch:
    job: Job
    drivers: list[Driver]
    folder: Path

    @property
    def name(self) -> str:
        return f"{self.job.name} [{', '.join(driver.name for driver in self.drivers)}]"


@dataclass
class Running:
    batch: Batch
    process: subprocess.Popen[bytes]
    log: IO[bytes]
    started: float
    rejected: bool = False                  # one of its runs was no good
    cut_short: bool = False                 # a quiet net still rings, so the drivers that are left start anew
    next_look: float = 0.0                  # simulated seconds at which it may be quiet
    solving_since: float | None = None      # when the first timesteps came in, after the operator build


def duration(seconds: float) -> str:
    return f"{seconds:.0f} s" if seconds < 120 else f"{seconds / 60:.0f} min" if seconds < 7200 else f"{seconds / 3600:.1f} h"


def batches_of(config: Config, jobs: list[Job]) -> list[Batch]:
    """The drivers that still have to run, `config.batch` at a time (0: all of a job together). With `max_ns` one at a time."""
    out = []
    for job in jobs:
        todo = job.todo()
        size = 1 if config.pulse.max_ns else config.batch or len(todo) or 1
        for i in range(0, len(todo), size):
            part = todo[i:i + size]
            folder = config.work_dir / "batches" / f"{job.group}.{job.scenario}.{part[0].name}"
            out.append(Batch(job, part, folder))
    return out


def run(config: Config, board: Board, config_path: Path, jobs: list[Job], parallel: int, threads: int, say: Say = print) -> bool:
    """Simulate everything that is not done yet or is outdated. Returns whether all of it worked.

    Ctrl-C keeps what is finished."""
    bring_up_to_date(config, board, jobs, say)
    send_finished(config, jobs, say)
    waiting = batches_of(config, jobs)
    total = sum(len(batch.drivers) for batch in waiting)
    say(f"{sum(len(job.selected()) for job in jobs) - total} runs done, {total} to go in {len(waiting)} batch(es)")
    running: list[Running] = []
    ok = True
    try:
        while waiting or running:
            while waiting and len(running) < parallel:
                running.append(_start(waiting.pop(0), config_path, threads, say))
            time.sleep(POLL_SECONDS)
            for item in list(running):
                ended = item.process.poll() is not None
                _note_start(item, say)
                if ended and config.fields:
                    _split_fields(config, board, item, say)
                if ended or not config.fields:      # the field file can't be read while the solver writes it
                    _collect(config, item, say)
                if ended:
                    running.remove(item)
                    if item.cut_short:
                        waiting[:0] = _rest(item)
                    else:
                        ok &= _finish(item, say)
    except KeyboardInterrupt:
        say("stopping; finished runs are kept, and the same command carries on")
        ok = False
    finally:
        for item in running:
            item.process.terminate()
            item.process.wait()
            item.log.close()
    return send_finished(config, jobs, say) and ok


def bring_up_to_date(config: Config, board: Board, jobs: list[Job], say: Say = print) -> None:
    """After a change to the board or the config: keep the runs that still hold, move the others out of the way."""
    for job in jobs:
        state = upkeep.review(job, config, board)
        for folder in upkeep.confirm(job, state):
            say(f"archive failed: could not note in the zip of {folder} that the run still holds")
        if place := upkeep.set_aside(job, config):
            say(f"outdated  {job.name} [{', '.join(state.outdated)}]: the model has changed. The old runs are now in {place}")
        if state.unknown:
            say(f"CHECK  {job.name} [{', '.join(state.unknown)}]: finished before models had a checksum, so nobody can tell "
                "whether they are up to date. Delete them to have them done again")


def _start(batch: Batch, config_path: Path, threads: int, say: Say) -> Running:
    shutil.rmtree(batch.folder, ignore_errors=True)
    batch.folder.mkdir(parents=True)
    log = (batch.folder / "solver.log").open("wb")
    command = [sys.executable, "-m", "kicad_openems", "_solve", str(config_path), batch.job.name, str(batch.folder),
               str(threads), batch.job.facts["model_sha256"], *(driver.name for driver in batch.drivers)]
    say(f"start  {batch.name}")
    return Running(batch, subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT), log, time.time())


def _split_fields(config: Config, board: Board, item: Running, say: Say) -> None:
    batch = item.batch
    try:
        fields.split(batch.job, batch.job.model(config, board), batch.folder, [driver.name for driver in batch.drivers])
    except (OSError, KeyError, ValueError) as e:
        say(f"CHECK  {batch.name}: no fields: {e}")


def _note_start(item: Running, say: Say) -> None:
    if item.solving_since is None and last_time(item.batch.folder / "port_ut_0") > 0:
        item.solving_since = time.time()
        say(f"build  {item.batch.name}: {duration(item.solving_since - item.started)}")


def _collect(config: Config, item: Running, say: Say) -> None:
    batch, pulse = item.batch, config.pulse
    period = pulse.time_ns * 1e-9
    probe = batch.folder / "port_ut_0"
    if item.rejected or item.cut_short or item.solving_since is None:
        return
    if pulse.max_ns:
        reached = _quiet_after(config, item, say)
        if reached is None:
            return
        period = reached
    for driver, problems in collect(batch.job, batch.folder, batch.drivers, period * 1e9, strict=not config.fields):
        for problem in problems:
            say(f"CHECK  {batch.job.name}/{driver.name}: {problem}")
        if problems and not config.fields:
            item.rejected = True
            say(f"REJECTED {batch.job.name}/{driver.name}: not a result. Stopping this batch, because it would spoil what comes after it. "
                f"The files are in {batch.job.rejected_dir(driver)}")
            item.process.terminate()
            return
        share = min(1.0, last_time(probe) / (period * len(batch.drivers)))
        spent = time.time() - (item.solving_since or item.started)
        left = f", {duration(spent / share * (1 - share))} left in this batch" if share < 0.99 else ""
        say(f"done   {batch.job.name}/{driver.name}{left}")
        _send(config, batch.job.run_dir(driver), say)
        if pulse.max_ns:
            item.process.terminate()                    # it would go on to max_ns
            return
        if not config.fields and driver is not batch.drivers[-1] and still_rings(batch.job, driver):
            say(f"       {batch.job.name}: a net that nothing drives still rings. The next driver starts in a new simulation, from silence")
            item.cut_short = True
            item.process.terminate()
            return


def _quiet_after(config: Config, item: Running, say: Say) -> float | None:
    """With `max_ns`: the simulated seconds after which the only run of a batch can be collected, or None to go on."""
    job, folder, driver = item.batch.job, item.batch.folder, item.batch.drivers[0]
    shortest = config.pulse.time_ns * 1e-9
    at_the_end = item.process.poll() == 0               # asked before reading, so the files are complete. The last sample falls short of max_ns
    reached = min(last_time(folder / f"port_{kind}_{number}") for number in range(len(job.ports)) for kind in ("ut", "it"))
    if job.is_done(driver) or reached <= 0 or not at_the_end and reached < max(item.next_look, 0.999 * shortest):
        return None
    left = ring_down(job, folder, driver, reached, max(shortest / 5, reached / 20))         # not less than Run.tail() looks at
    if left is None or at_the_end:
        return reached
    say(f"       {item.batch.name}: {left:.2%} still rings after {reached * 1e9:.1f} ns, going on")
    item.next_look = reached + shortest / 5
    return None


def _rest(item: Running) -> list[Batch]:
    """A new batch for the drivers that a batch did not get to."""
    item.log.close()
    shutil.rmtree(item.batch.folder)
    left = [driver for driver in item.batch.drivers if not item.batch.job.is_done(driver)]
    return [Batch(item.batch.job, left, item.batch.folder.with_name(f"{item.batch.job.group}.{item.batch.job.scenario}.{left[0].name}"))]


def _log(item: Running) -> str:
    return (item.batch.folder / "solver.log").read_text(errors="replace")


def _finish(item: Running, say: Say) -> bool:
    """Tidy up after a batch. The raw files go once they are split into runs; after a failure everything stays."""
    item.log.close()
    lost = re.findall(r"Unused primitive \(type: Box\) detected in property: (?:plane|package)_([^!]+)!", _log(item))
    if lost:
        say(f"CHECK  {item.batch.name}: openEMS left out the ground sheet of {', '.join(sorted(set(lost)))}. "
            "Do not use these runs")
    missing = [driver.name for driver in item.batch.drivers if not item.batch.job.is_done(driver)]
    if missing:
        log = item.batch.folder / "solver.log"
        say(f"FAILED {item.batch.job.name}: {', '.join(missing)} (exit code {item.process.returncode}), see {log}")
        return False
    shutil.rmtree(item.batch.folder)
    return True


def send_finished(config: Config, jobs: list[Job], say: Say = print) -> bool:
    """Archive finished runs that are not archived yet. Returns whether that worked."""
    done = [job.run_dir(driver) for job in jobs for driver in job.drivers if job.is_done(driver)]
    return all([_send(config, run_dir, say) for run_dir in done])


def _send(config: Config, run_dir: Path, say: Say) -> bool:
    """An unreachable archive must not stop the simulations: say so, and try again at the end."""
    try:
        target = archive.send(run_dir, config.archive)
    except OSError as e:
        say(f"archive failed for {run_dir}: {e}")
        return False
    if target:
        say(f"zip    {target}")
    return True
