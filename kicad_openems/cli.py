"""Command line. Exit codes: 0 fine, 1 a simulation, a check or the archive failed, 2 bad config, board or installation."""
import argparse
import os
import sys
from importlib.util import find_spec
from pathlib import Path

from . import results
from .board import Board
from .board import load as load_board
from .config import Config
from .config import load as load_config
from .simulate import schedule, upkeep
from .simulate.jobs import Job, jobs_of

BYTES_PER_CELL = 120                 # measured with openEMS 0.37, including the operator build


def _load(args: argparse.Namespace) -> tuple[Config, Board, list[Job]]:
    config = load_config(args.config)
    if getattr(args, "batch", None) is not None:
        config.batch = args.batch
    if getattr(args, "field_cells", None) is not None:
        if args.field_cells < 1:
            raise ValueError("--field-cells must be 1 or more")
        config.field_cells = args.field_cells
    if getattr(args, "archive", None):
        config.archive.dir = args.archive
    board = load_board(config.board)
    return config, board, jobs_of(config, board, args.only)


def cmd_plan(args: argparse.Namespace) -> int:
    """What would run, how big it is, and anything suspicious. Needs no openEMS."""
    config, board, jobs = _load(args)
    for job in jobs:
        model = job.model(config, board)
        r, cells = model.region, model.grid.cells
        state = upkeep.review(job, config, board)
        outdated = state.outdated
        print(f"{job.name}: {len(job.selected())} runs, {len(job.todo())} to do"
              + (f", {len(outdated)} of them because the model has changed" if outdated else ""))
        print(f"  region {r.x1 - r.x0:.1f} x {r.y1 - r.y0:.1f} mm, {cells / 1e6:.2f} Mcells, {model.steps} steps per run, "
              f"{cells * BYTES_PER_CELL / 1e9:.1f} GB RAM")
        print(f"  {model.fit()}")
        if args.speed:
            minutes = cells * model.steps / (args.speed * 1e6) / 60
            print(f"  {minutes:.1f} min per run at {args.speed:.0f} Mcells/s, {minutes * len(job.todo()):.0f} min in all")
        for port in job.ports:
            load = f"{port.load.ohm:g} ohm" + (f" || {port.load.pf:g} pF" if port.load.pf else "")
            print(f"  {port.name:24} {port.pad.layer:7} {load}{'  drives' if port.drives else ''}")
        for warning in [f"WARNING: {text}" for text in model.warnings()] + upkeep.warnings(state):
            print(f"  {warning}")
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    config, board, jobs = _load(args)
    _need_openems()
    if config.fields and find_spec("h5py") is None:
        raise ValueError("fields needs h5py: pip install h5py")
    for job in jobs:                        # stops here if a model is impossible, before anything runs
        state = upkeep.review(job, config, board)
        for warning in upkeep.warnings(state):
            print(f"{job.name}: {warning}")
        if job.todo():
            for warning in job.model(config, board).warnings():
                print(f"{job.name}: WARNING: {warning}")
    threads = args.threads or max(1, (os.cpu_count() or 1) // args.jobs)
    return 0 if schedule.run(config, board, Path(args.config), jobs, args.jobs, threads) else 1


def cmd_check(args: argparse.Namespace) -> int:
    """Are the finished runs still those of the board and the config, and is anything close to them left out? Needs no openEMS."""
    config, board, jobs = _load(args)
    complete = True
    for job in jobs:
        state = upkeep.review(job, config, board)
        print(f"{job.name}\n  " + "\n  ".join(upkeep.describe(state)))
        for folder in upkeep.confirm(job, state):
            print(f"  archive failed: could not note in the zip of {folder} that the run still holds")
            complete = False
        complete &= not (state.outdated or state.unknown or state.missing or state.neighbours)
    return 0 if complete else 1


def cmd_archive(args: argparse.Namespace) -> int:
    config, _, jobs = _load(args)
    if not config.archive.dir:
        raise ValueError("say where to: --archive DIR, or archive.dir in the config")
    return 0 if schedule.send_finished(config, jobs) else 1


def cmd_show(args: argparse.Namespace) -> int:
    """The settled and the highest voltage at every pad, for a quick look at finished runs."""
    _, _, jobs = _load(args)
    for job in jobs:
        for driver in job.drivers:
            folder = job.run_dir(driver)
            if not (folder / "port_ut_0").is_file():
                continue
            run = results.load(folder)
            print(f"{job.name}/{driver.name}: should settle at {run.expected_dc():.4f}")
            for problem in run.problems():
                print(f"  CHECK: {problem}")
            for port in run.info["ports"]:
                name = port["name"]
                print(f"  {name:24} settles at {run.dc_gain(name):+.4f}, peak {run.peak(name):.4f}")
    return 0


def _need_openems() -> None:
    if find_spec("openEMS") is None or find_spec("CSXCAD") is None:
        raise ValueError(f"{sys.executable} has no openEMS. Install it with tools/install_openems.sh, "
                         "then use the Python it prints")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="kicad-openems", description="Turn nets of a KiCad board into openEMS "
                                 "simulations and run them.")
    sub = ap.add_subparsers(dest="command", required=True, metavar="{plan,run,check,show,archive}")
    for name, fn, text in (("plan", cmd_plan, "show runs, size and loads; needs no openEMS"),
                           ("run", cmd_run, "simulate what is not done yet, or no longer matches the board"),
                           ("check", cmd_check, "tell which finished runs still match the board; needs no openEMS"),
                           ("show", cmd_show, "print settled and peak voltages of finished runs"),
                           ("archive", cmd_archive, "zip finished runs and move them to the archive")):
        p = sub.add_parser(name, help=text)
        p.set_defaults(fn=fn)
        p.add_argument("config")
        p.add_argument("--only", nargs="+", metavar="GROUP[/SCENARIO[/NET]]")
        if name == "plan":
            p.add_argument("--speed", type=float, metavar="MCELLS_PER_S", help="solver speed, for a time estimate")
        if name == "run":
            p.add_argument("-j", "--jobs", type=int, default=1, help="batches at the same time")
            p.add_argument("-t", "--threads", type=int, default=0, help="threads per batch")
            p.add_argument("--batch", type=int, help="drivers per operator build; 0 = all of a scenario, 1 = none shared")
            p.add_argument("--field-cells", type=int, metavar="N",
                           help="with fields: true, average the saved field over N x N cells")
        if name in ("run", "archive"):
            p.add_argument("--archive", metavar="DIR", help="move a zip of every finished run here")
    p = sub.add_parser("_solve")                  # one batch, started by `run`
    p.add_argument("config")
    p.add_argument("job")
    p.add_argument("folder")
    p.add_argument("threads", type=int)
    p.add_argument("model")
    p.add_argument("drivers", nargs="+")
    p.set_defaults(fn=cmd_solve)
    args = ap.parse_args(argv)
    try:
        return int(args.fn(args))
    except (ValueError, OSError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2


def cmd_solve(args: argparse.Namespace) -> int:
    from .simulate.solve import solve
    solve(args.config, args.job, args.folder, args.threads, args.model, args.drivers)
    return 0
