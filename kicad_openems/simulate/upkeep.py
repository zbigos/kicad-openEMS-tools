"""Finished runs after a change to the board or the config: which still hold, and which have to be done again."""
import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

from ..board import Board
from ..config import Config
from ..model.fingerprint import fingerprint
from ..model.neighbours import Neighbour, neighbours
from . import archive
from .jobs import Job, save_info


@dataclass
class State:
    """The drivers of a job, by what has become of their runs."""
    current: list[str] = field(default_factory=list)         # simulated with the model as it is now
    outdated: list[str] = field(default_factory=list)        # the model has changed since
    unknown: list[str] = field(default_factory=list)         # from before models had a checksum
    missing: list[str] = field(default_factory=list)
    neighbours: list[Neighbour] = field(default_factory=list)       # signals close to the group that are not in the model


def review(job: Job, config: Config, board: Board) -> State:
    """Compare a job's finished runs with its model. Outdated ones count as not done from here on. Changes no files."""
    model = job.model(config, board)
    state = State(neighbours=neighbours(model))
    job.facts["model_sha256"] = fingerprint(model, job.drivers)
    job.facts["not_simulated"] = [{**asdict(one), "gap_mm": round(one.gap_mm, 3), "length_mm": round(one.length_mm, 2)}
                                  for one in state.neighbours]
    for driver in job.drivers:
        file = job.run_dir(driver) / "run.json"
        if not file.is_file():
            state.missing.append(driver.name)
            continue
        simulated = json.loads(file.read_text()).get("model_sha256")
        kind = state.unknown if simulated is None else state.current if simulated == job.facts["model_sha256"] else state.outdated
        kind.append(driver.name)
    job.outdated = set(state.outdated)
    return state


def confirm(job: Job, state: State) -> list[Path]:
    """Note in the current runs that they also hold for the board as it is now, and what runs next to the group there.

    Returns those whose zip was out of reach."""
    failed = []
    now = job.facts["board_sha256"]
    for driver in job.drivers:
        folder = job.run_dir(driver)
        if driver.name not in state.current:
            continue
        info = json.loads((folder / "run.json").read_text())
        known = now == info["board_sha256"] or now in info.get("also_boards", [])
        if known and info.get("not_simulated") == job.facts["not_simulated"]:
            continue
        if not known:
            info["also_boards"] = [*info.get("also_boards", []), now]
        info["not_simulated"] = job.facts["not_simulated"]
        try:                         # the zip first: if that fails, the next time tries both again
            archive.update_info(folder, info)
        except OSError:
            failed.append(folder)
            continue
        save_info(folder, info)
    return failed


def set_aside(job: Job, config: Config) -> Path | None:
    """Move outdated runs out of the way, to work/outdated, so that new ones can take their place."""
    target = None
    for driver in job.drivers:
        if driver.name in job.outdated:
            folder = job.run_dir(driver)
            simulated = json.loads((folder / "run.json").read_text())["model_sha256"]
            target = config.work_dir / "outdated" / job.group / job.scenario
            place = target / f"{driver.name}.{simulated[:8]}"
            place.parent.mkdir(parents=True, exist_ok=True)
            number = 2
            while place.exists():
                place = target / f"{driver.name}.{simulated[:8]}.{number}"
                number += 1
            folder.rename(place)
    job.outdated = set()
    return target


def describe(state: State) -> list[str]:
    """For people, one line for each kind that there is."""
    lines = [(state.current, "up to date"), (state.outdated, "OUTDATED, the model has changed"),
             (state.unknown, "without a checksum of the model, so nobody can tell. Delete them to have them done again"),
             (state.missing, "not done")]
    return [f"{len(names)} {what}: {', '.join(names)}" for names, what in lines if names] + warnings(state)


def warnings(state: State) -> list[str]:
    return [f"WARNING: {one}, and is not simulated. Add it to the group, or to neighbours.ignore if it does not matter"
            for one in state.neighbours]
