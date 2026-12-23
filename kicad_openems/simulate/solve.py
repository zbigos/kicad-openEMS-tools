"""One batch in a process of its own: build the model, run the solver, leave the probe files in the folder."""
import os
from pathlib import Path

from ..board import load as load_board
from ..config import load as load_config
from ..model.build import build
from ..model.fingerprint import fingerprint
from .jobs import jobs_of


def solve(config_path: str, job_name: str, folder: str, threads: int, expected: str, driver_names: list[str]) -> None:
    """`expected` is the checksum of the model when the run command started."""
    config = load_config(config_path)
    board = load_board(config.board)
    job = jobs_of(config, board, [job_name])[0]
    drivers = [driver for driver in job.drivers if driver.name in driver_names]
    model = job.model(config, board)
    if fingerprint(model, job.drivers) != expected:
        raise ValueError("the board or the config has changed since this was started. Run the same command again")
    fdtd = build(model, drivers)
    target = str(Path(folder).resolve())          # openEMS changes directory
    fdtd.Run(target, cleanup=False, verbose=1, numThreads=threads or os.cpu_count() or 1)
