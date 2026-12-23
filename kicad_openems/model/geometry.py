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
        z += np.linspace(sheet, surface + up * max(mesh.air_mm, 1.5 * mesh.package_mm), 3).tolist()
    return Grid(np.arange(region.x0, region.x1 + step / 2, step), np.arange(region.y0, region.y1 + step / 2, step),
                np.unique([level(value) for value in z]))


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
    odd = np.zeros(len(points), bool)
    corners = np.array(outline)
    for (ax, ay), (bx, by) in zip(np.roll(corners, 1, axis=0), corners):
        rows = (ay > points[:, 1]) != (by > points[:, 1])
        if rows.any():
            odd[rows] ^= points[rows, 0] < ax + (points[rows, 1] - ay) * (bx - ax) / (by - ay)
    return odd


def strip(a: Point, b: Point, width: float) -> list[Point]:
    """The rectangle of a straight track, without its round ends."""
    length = math.dist(a, b) or 1e-9
    nx, ny = (a[1] - b[1]) / length * width / 2, (b[0] - a[0]) / length * width / 2
    return [(a[0] + nx, a[1] + ny), (b[0] + nx, b[1] + ny), (b[0] - nx, b[1] - ny), (a[0] - nx, a[1] - ny)]


def octagon(centre: Point, radius: float) -> list[Point]:
    """Stands in for the round end of a track, and fills the corner between two segments."""
    angles = [math.pi / 8 + k * math.pi / 4 for k in range(8)]
    return [(centre[0] + radius * math.cos(a), centre[1] + radius * math.sin(a)) for a in angles]
