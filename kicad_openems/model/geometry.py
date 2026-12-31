"""Shapes and mesh lines, free of openEMS."""
import math
from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

from ..board import Board, Point
from ..board.stackup import Stackup, level
from ..config import Mesh
from .nets import Port

SPEED_OF_LIGHT = 299792458.0


@dataclass
class Region:
    """The part of the board that is simulated (mm)."""
    x0: float
    x1: float
    y0: float
    y1: float

    def contains(self, p: Point, margin: float = 0.0) -> bool:
        return (self.x0 + margin <= p[0] <= self.x1 - margin) and (self.y0 + margin <= p[1] <= self.y1 - margin)


@dataclass
class Grid:
    x: NDArray[np.float64]
    y: NDArray[np.float64]
    z: NDArray[np.float64]

    @property
    def cells(self) -> int:
        return len(self.x) * len(self.y) * len(self.z)

    def timestep(self) -> float:
        """The Courant limit in seconds. openEMS ends up close to it."""
        inverse = sum(1 / (float(np.min(np.diff(lines))) * 1e-3) ** 2 for lines in (self.x, self.y, self.z))
        return 1 / (SPEED_OF_LIGHT * math.sqrt(inverse))


def region_of(board: Board, ports: list[Port], terminators: set[str], margin: float) -> Region:
    """Around all copper of the nets, their pads, and the whole of each terminator (its ground side matters too)."""
    nets = {port.net for port in ports}
    points = [p for track in board.tracks if track.net in nets for p in track.points]
    points += [port.pad.at for port in ports]
    points += [pad.at for pad in board.pads if pad.ref in terminators]
    xs, ys = zip(*points)
    return Region(min(xs) - margin, max(xs) + margin, min(ys) - margin, max(ys) + margin)


def grid_of(region: Region, stackup: Stackup, mesh: Mesh) -> Grid:
    step = mesh.xy_mm
    z: list[float] = []
    for slab in stackup.slabs:
        z += np.linspace(slab.top, slab.bottom, mesh.dielectric_cells + 1).tolist()
    for surface, up in ((stackup.top, 1), (stackup.bottom, -1)):
        sheet = surface + up * mesh.package_mm
        z += [surface + up * mesh.package_mm / 2]
        z += [sheet + up * height for height in _air(max(mesh.air_mm, 1.5 * mesh.package_mm) - mesh.package_mm, mesh.package_mm)]
    x, y = (np.arange(first, last + step / 2, step, dtype=np.float64)
            for first, last in ((region.x0, region.x1), (region.y0, region.y1)))
    return Grid(x, y, np.unique([level(value) for value in z]))


def _air(height: float, first: float, growth: float = 1.6) -> list[float]:
    """Lines from 0 to `height`: two equal cells, or more that grow gently if those would be larger than `first`."""
    if height <= 2 * first:
        return [0, height / 2, height]
    n = 2
    while height * (growth - 1) / (growth ** n - 1) > first:
        n += 1
    return [height * (growth ** k - 1) / (growth ** n - 1) for k in range(n + 1)]


def clip(outline: list[Point], r: Region) -> list[Point]:
    """The part of a polygon inside the region (Sutherland-Hodgman). Separate parts stay joined along the edge."""
    points = outline
    for axis, limit, sign in ((0, r.x0, 1), (0, r.x1, -1), (1, r.y0, 1), (1, r.y1, -1)):
        out: list[Point] = []
        for a, b in zip(points[-1:] + points[:-1], points):
            da, db = sign * (a[axis] - limit), sign * (b[axis] - limit)
            if (da < 0) != (db < 0):
                t = da / (da - db)
                out.append((a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1])))
            if db >= 0:
                out.append(b)
        points = out
    return points


def inside(outline: list[Point], points: NDArray[np.float64]) -> NDArray[np.bool_]:
    """Which of the points (one per row) lie in a polygon. A slit to a hole counts twice, so it cancels out."""
    order = np.argsort(points[:, 1], kind="stable")          # by height, so that each edge finds its points at once
    x, y = points[order].T
    odd = np.zeros(len(points), bool)
    ends = np.array(outline)
    starts = np.roll(ends, 1, axis=0)
    first = np.searchsorted(y, np.minimum(starts[:, 1], ends[:, 1]))
    last = np.searchsorted(y, np.maximum(starts[:, 1], ends[:, 1]))
    for i in np.nonzero(first < last)[0]:
        (ax, ay), (bx, by), rows = starts[i], ends[i], slice(first[i], last[i])
        odd[rows] ^= x[rows] < ax + (y[rows] - ay) * (bx - ax) / (by - ay)
    out = np.zeros(len(points), bool)
    out[order] = odd
    return out


def raster(outline: list[Point], grid: Grid) -> NDArray[np.bool_]:
    """The mesh nodes in a polygon, as [y, x]. Of two opposite edges that both lie on mesh lines, one counts."""
    out = np.zeros((len(grid.y), len(grid.x)), bool)
    corners = np.array(outline)
    (x0, y0), (x1, y1) = corners.min(0), corners.max(0)
    rows, columns = (grid.y > y0 - 1e-5) & (grid.y < y1), (grid.x > x0 - 1e-5) & (grid.x < x1)
    if rows.any() and columns.any():
        x, y = np.meshgrid(grid.x[columns] + 1e-6, grid.y[rows] + 1e-6)      # not left to rounding
        out[np.ix_(rows, columns)] = inside(outline, np.stack([x.ravel(), y.ravel()], 1)).reshape(x.shape)
    return out


def boxes(nodes: NDArray[np.bool_]) -> list[tuple[int, int, int, int]]:
    """Rectangles (x0, x1, y0, y1 as node numbers) that hold every mesh edge with both ends in the copper, and no other.

    Left to itself, openEMS makes an edge metal if its middle is in the copper. Along a trace that gives rows of loose
    stubs, like a comb, and the signal comes out several percent too slow.
    """
    out = []
    for mask, swap in ((nodes, False), (nodes.T, True)):
        open_runs: dict[tuple[int, int], int] = {}
        for i in range(len(mask) + 1):
            runs = set()
            if i < len(mask):
                steps = np.flatnonzero(np.diff(np.concatenate([[False], mask[i], [False]]).astype(np.int8)))
                runs = {(int(a), int(b) - 1) for a, b in zip(steps[::2], steps[1::2]) if b - a > 1}
            for run in [run for run in open_runs if run not in runs]:
                first = open_runs.pop(run)
                out.append((first, i - 1, *run) if swap else (*run, first, i - 1))
            for run in runs:
                open_runs.setdefault(run, i)
    return out


def strip(a: Point, b: Point, width: float) -> list[Point]:
    """The rectangle of a straight track, without its round ends."""
    length = math.dist(a, b) or 1e-9
    nx, ny = (a[1] - b[1]) / length * width / 2, (b[0] - a[0]) / length * width / 2
    return [(a[0] + nx, a[1] + ny), (b[0] + nx, b[1] + ny), (b[0] - nx, b[1] - ny), (a[0] - nx, a[1] - ny)]


def octagon(centre: Point, radius: float) -> list[Point]:
    """Stands in for the round end of a track, and fills the corner between two segments."""
    angles = [math.pi / 8 + k * math.pi / 4 for k in range(8)]
    return [(centre[0] + radius * math.cos(a), centre[1] + radius * math.sin(a)) for a in angles]
