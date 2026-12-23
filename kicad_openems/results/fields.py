"""The electric field under each signal layer over time, for animations. Needs h5py.

openEMS records Ez halfway between a signal layer and its nearest plane, for all drivers of a batch in one file. Here
that is cut into one fields.npz per run. docs/config.md describes what is in it.
"""
import math
from pathlib import Path

import numpy as np
from numpy.typing import NDArray

from ..model.build import Model
from ..simulate.jobs import Job

Dump = tuple[NDArray[np.float64], NDArray[np.float32]]


def split(job: Job, model: Model, batch_dir: Path, names: list[str]) -> None:
    """Write the fields of every driver in `names`, the batch's drivers in order."""
    dumps = {layer: read_dump(batch_dir / f"Ez_{layer}.h5") for layer in model.field_heights()}
    window = model.config.pulse.time_ns * 1e-9
    drivers = {driver.name: driver for driver in job.drivers}
    for i, name in enumerate(names):
        cut = {}
        for layer, (times, frames) in dumps.items():
            inside = (times >= i * window) & (times < (i + 1) * window)
            cut[layer] = (times[inside] - i * window, frames[inside])
        if all(len(times) for times, _ in cut.values()):
            _write(job.run_dir(drivers[name]) / "fields.npz", model, cut)


def read_dump(path: Path) -> Dump:
    """Times (s) and Ez (V/m) as [time, y, x] of a dump of one horizontal plane."""
    import h5py
    with h5py.File(path, "r") as h:
        data = h["FieldData/TD"]
        # openEMS 0.37 writes [Ex Ey Ez, x, y, z] and says so
        if any(data[key].attrs.get("d_order") not in ("NXYZ", b"NXYZ") for key in data):
            raise ValueError(f"{path.name} has an unknown axis order")
        keys = sorted(data, key=int)
        times = np.array([float(np.ravel(data[key].attrs["time"])[0]) for key in keys])
        frames = np.stack([np.asarray(data[key], dtype=np.float32)[2, :, :, 0].T for key in keys])
    return times, frames


def _write(path: Path, model: Model, cut: dict[str, Dump]) -> None:
    grid, half = model.grid, model.config.mesh.xy_mm / 2
    out: dict[str, NDArray[np.floating]] = {
        "x_mm": np.array([grid.x[0] - half, grid.x[-1] + half]), "y_mm": np.array([grid.y[0] - half, grid.y[-1] + half])}
    # Digits far below the strongest field are noise, and noise does not compress.
    peak = max(float(np.abs(frames).max()) for _, frames in cut.values()) or 1.0
    step = 2.0 ** (math.floor(math.log2(peak)) - 14)
    for layer, (times, frames) in cut.items():
        out[layer] = (np.round(frames / step) * step).astype(np.float16)
        out[f"{layer}.time_ps"] = times * 1e12
        out[f"{layer}.z_mm"] = np.array(model.field_heights()[layer][0])
    path.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(path, allow_pickle=False, **out)
