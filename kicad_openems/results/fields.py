"""The electric field under each signal layer over time, for animations. Needs h5py.

openEMS records Ez halfway between a signal layer and its nearest plane, for all drivers of a batch in one file. Here
that is cut into one fields.npz per run. docs/config.md describes what is in it.
"""
from pathlib import Path
from typing import Any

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


def coarsen(frames: NDArray[np.float32], cells: int) -> NDArray[np.float32]:
    """Average blocks of cells x cells. What is left over at the far edges is dropped."""
    n, ny, nx = frames.shape[0], frames.shape[1] // cells, frames.shape[2] // cells
    if not ny or not nx:
        raise ValueError(f"field_cells {cells} is more than the {frames.shape[2]} x {frames.shape[1]} cells there are")
    blocks = frames[:, :ny * cells, :nx * cells].reshape(n, ny, cells, nx, cells)
    return np.asarray(blocks.mean((2, 4)), np.float32)


def _write(path: Path, model: Model, cut: dict[str, Dump]) -> None:
    """Eight bits are enough to look at. Every layer has a scale of its own, so that weak ones keep their detail."""
    cells, xy = model.config.field_cells, model.config.mesh.xy_mm
    out: dict[str, NDArray[Any]] = {}
    for layer, (times, frames) in cut.items():
        small = coarsen(frames, cells)
        scale = float(np.abs(small).max()) / 127 or 1.0
        out[layer] = np.round(small / scale).astype(np.int8)
        out[f"{layer}.scale"] = np.array(scale)
        out[f"{layer}.time_ps"] = times * 1e12
        out[f"{layer}.z_mm"] = np.array(model.field_heights()[layer][0])
        for axis, lines, count in (("x", model.grid.x, small.shape[2]), ("y", model.grid.y, small.shape[1])):
            first = lines[0] - xy / 2
            out[f"{axis}_mm"] = np.array([first, first + count * cells * xy])
    path.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(path, allow_pickle=False, **out)
