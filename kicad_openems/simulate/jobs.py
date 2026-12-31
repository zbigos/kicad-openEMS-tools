"""The runs a config asks for, where their results go, and splitting a shared simulation back into runs.

One openEMS simulation (a batch) excites several drivers in turn. Its probe files are cut at the turns, so every driver
ends up with a folder of its own that looks as if it had been simulated alone.
"""
import hashlib
import json
import math
import shutil
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
from numpy.typing import NDArray

from ..board import Board
from ..config import Config, Scenario
from ..model.build import Model
from ..model.nets import Driver, Port, drivers_of, ports_of

PROBES = ("port_ut", "port_it")          # voltage and current files of openEMS, one per port


@dataclass
class Job:
    """One group in one scenario: runs that share their model."""
    group: str
    scenario: str
    drivers: list[Driver]
    ports: list[Port]
    settings: Scenario
    folder: Path
    facts: dict[str, Any] = field(default_factory=dict)          # copied into run.json
    outdated: set[str] = field(default_factory=set)              # drivers with a run of an older model, see upkeep.py
    wanted: set[str] | None = None                               # the drivers to run here; None for all of them

    @property
    def name(self) -> str:
        return f"{self.group}/{self.scenario}"

    def run_dir(self, driver: Driver) -> Path:
        return self.folder / driver.name

    def rejected_dir(self, driver: Driver) -> Path:
        """Where a run stays that must not be used. Beside `runs`, so that nobody finds it there."""
        return self.folder.parents[2] / "rejected" / self.group / self.scenario / driver.name

    def is_done(self, driver: Driver) -> bool:
        return driver.name not in self.outdated and (self.run_dir(driver) / "run.json").is_file()

    def todo(self) -> list[Driver]:
        return [driver for driver in self.selected() if not self.is_done(driver)]

    def selected(self) -> list[Driver]:
        return [driver for driver in self.drivers if self.wanted is None or driver.name in self.wanted]

    def model(self, config: Config, board: Board) -> Model:
        return Model.plan(config, board, self.ports, self.settings.refs())


def jobs_of(config: Config, board: Board, only: list[str] | None = None) -> list[Job]:
    """`only` holds group, group/scenario or group/scenario/net. With single nets, the others still are in the model."""
    out = []
    unknown = set(only or [])
    facts = dict(format=1, board=config.board.name, board_sha256=hashlib.sha256(config.board.read_bytes()).hexdigest(),
                 fmax_ghz=config.pulse.fmax_ghz)
    for name, group in config.groups.items():
        drivers = drivers_of(board, group)
        for key, scenario in group.scenarios.items():
            whole = not only or bool({name, f"{name}/{key}"} & set(only))
            wanted = {driver.name for driver in drivers if whole or f"{name}/{key}/{driver.name}" in (only or [])}
            unknown -= {name, f"{name}/{key}", *(f"{name}/{key}/{driver}" for driver in wanted)}
            if wanted:
                ports = ports_of(board, config, drivers, scenario, group.quiet)          # of all nets, or crosstalk would be missing
                out.append(Job(name, key, drivers, ports, scenario, config.work_dir / "runs" / name / key, dict(facts),
                               wanted=None if whole else wanted))
    if unknown:
        raise ValueError(f"nothing matches {sorted(unknown)}; groups: {list(config.groups)}")
    return out


def read_probe(path: Path) -> NDArray[np.float64]:
    """Rows of (time, value). A last line that is still being written is dropped."""
    text = path.read_text()
    lines = text[:text.rfind("\n") + 1].splitlines()
    rows = [line.split() for line in lines if line and not line.startswith("%")]
    return np.array([[float(row[0]), float(row[1])] for row in rows]).reshape(-1, 2)


def last_time(path: Path) -> float:
    """Simulated time a probe has reached, from the end of the file."""
    if not path.is_file():
        return 0.0
    with path.open("rb") as f:
        f.seek(max(0, path.stat().st_size - 400))
        lines = f.read().decode().split("\n")[:-1]
    try:
        return float(lines[-1].split()[0])
    except (IndexError, ValueError):
        return 0.0


def collect(job: Job, batch_dir: Path, drivers: list[Driver], time_ns: float, strict: bool = True) -> list[tuple[Driver, list[str]]]:
    """Write the runs of a batch that are complete and not written yet, and say what is wrong with them. Safe while the solver is still going.

    It stops at the first bad one: whatever is left of it would be in the next. A bad run goes to `rejected`, where nothing takes it for a result.
    Not `strict`: it is kept, and the batch goes on. That is for films of the field, which are only for looking at."""
    window = time_ns * 1e-9
    probes = [batch_dir / name for name in _probes(job)]
    reached = min((last_time(path) for path in probes), default=0.0)
    slack = 1e-3 * window                                      # the last sample falls a little short of the end
    ready = [(i, driver) for i, driver in enumerate(drivers)
             if reached >= (i + 1) * window - slack - _sample_time(probes[0]) and not job.is_done(driver)]
    if not ready:
        return []
    data = {path.name: read_probe(path) for path in probes}
    out: list[tuple[Driver, list[str]]] = []
    for i, driver in ready:
        out.append((driver, _write_run(job, driver, i, window, data, strict)))
        if strict and (out[-1][1] or still_rings(job, driver)):
            break
    return out


def ring_down(job: Job, batch_dir: Path, driver: Driver, reached: float, patience: float) -> float | None:
    """What still rings on the driven nets after `reached` seconds. `patience`: how long it has to be quiet.

    None: it is quiet, or the solver blew up. Then the run can be judged. Not before: a net that rings has not reached its level yet."""
    from ..results.ports import load

    data = {name: read_probe(batch_dir / name) for name in _probes(job)}
    with tempfile.TemporaryDirectory() as folder:
        _save(job, driver, Path(folder), 0.0, reached, data)
        run = load(folder)
        tail = run.tail(last=min(1.0, patience / reached))
        return None if run.settled(patience) or not math.isfinite(tail) else tail


def still_rings(job: Job, driver: Driver) -> bool:
    """A good run after which a quiet net still rings. The next driver needs a simulation of its own."""
    from ..results.ports import STILL, load

    return job.is_done(driver) and load(job.run_dir(driver)).tail(quiet=True) > STILL


def _probes(job: Job) -> list[str]:
    return [f"{kind}_{number}" for number in range(len(job.ports)) for kind in PROBES]


def _sample_time(path: Path) -> float:
    with path.open() as f:
        times = [float(line.split()[0]) for line, _ in zip((line for line in f if line[0] != "%"), range(2))]
    return times[1] - times[0] if len(times) == 2 else 0.0


def _write_run(job: Job, driver: Driver, order: int, window: float, data: dict[str, NDArray[np.float64]],
               strict: bool) -> list[str]:
    """Returns what is wrong with the run. Nothing: it is a result."""
    from ..results.ports import load                             # which reads probes with this module

    folder = job.rejected_dir(driver)
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    _save(job, driver, folder, order * window, window, data)
    problems = load(folder).problems()
    if problems and strict:
        return problems
    target = job.run_dir(driver)
    target.mkdir(parents=True, exist_ok=True)
    for file in sorted(folder.iterdir(), key=lambda file: file.name == "run.json"):
        file.replace(target / file.name)                         # run.json last: a run counts as done once it is there
    folder.rmdir()
    return problems


def _save(job: Job, driver: Driver, folder: Path, start: float, window: float, data: dict[str, NDArray[np.float64]]) -> None:
    """The files of one run, cut out of those of the batch."""
    for name, rows in data.items():
        part = rows[(rows[:, 0] >= start) & (rows[:, 0] < start + window)].copy()
        part[:, 0] -= start
        np.savetxt(folder / name, part, fmt="%.9g", delimiter="\t", header="t/s\tvalue", comments="% ")
    ports = [dict(number=k, name=p.name, net=p.net, ref=p.pad.ref, pad=p.pad.number, layer=p.pad.layer, x=p.pad.at[0],
                  y=p.pad.at[1], ohm=p.load.ohm, pf=p.load.pf, excite=driver.signs.get(p.net, 0) if p.drives else 0)
             for k, p in enumerate(job.ports)]
    info = dict(**job.facts, group=job.group, scenario=job.scenario, driver=driver.name, time_ns=window * 1e9, ports=ports,
                quiet=sorted({p.net for p in job.ports} - {net for one in job.drivers for net in one.signs}))
    save_info(folder, info)


def save_info(folder: Path, info: dict[str, Any]) -> None:
    temporary = folder / "run.json.part"
    temporary.write_text(json.dumps(info, indent=1) + "\n")
    temporary.rename(folder / "run.json")
