"""The board's real planes: which filled zones are in the model, what vias connect to, and which nets cross a split."""
import math

import numpy as np
from numpy.typing import NDArray

from ..board import Board, Pour, Via
from ..board.stackup import Stackup
from ..config import Config
from .geometry import Region, clip, inside


def ground_pours(board: Board, config: Config, region: Region) -> list[Pour]:
    """Filled copper of AC-ground nets on any layer, cut to the region."""
    cut = [Pour(pour.net, pour.layer, clip(pour.outline, region)) for pour in board.pours if config.is_ac_ground(pour.net)]
    return [pour for pour in cut if len(pour.outline) > 2]


def connects(via: Via, layer: str, pours: list[Pour]) -> bool:
    """Whether a via meets copper of its own net on a layer: under it, or at spokes that reach its rim."""
    angles = np.linspace(0, 2 * math.pi, 24, endpoint=False)
    rim = np.array(via.at) + 0.49 * via.size * np.stack([np.cos(angles), np.sin(angles)], 1)
    return any(inside(pour.outline, rim).any() for pour in pours if pour.net == via.net and pour.layer == layer)


def left_out(board: Board, config: Config) -> list[str]:
    """Nets with copper on a plane layer that are not AC ground."""
    return sorted({pour.net or "no net" for pour in board.pours
                   if pour.layer in config.planes and not config.is_ac_ground(pour.net)})


def split_crossings(board: Board, stackup: Stackup, nets: list[str], step: float = 0.1) -> list[str]:
    """Where tracks go from above one piece of a plane to above another. Holes in one piece do not count."""
    found = {}
    pieces = {name: [pour for pour in board.pours if pour.layer == name] for name in stackup.planes}
    tracks = [track for track in board.tracks if track.net in nets and track.layer in stackup.copper]
    lines = [np.concatenate([np.linspace(a, b, max(2, math.ceil(math.dist(a, b) / step) + 1))
                             for a, b in zip(track.points, track.points[1:])]) for track in tracks]
    if not lines:
        return []
    ends = np.cumsum([len(points) for points in lines])[:-1]
    under = {name: np.split(_piece_under(pours, np.concatenate(lines)), ends) for name, pours in pieces.items()}
    seen: dict[tuple[str, str, str], int] = {}
    for number, (track, points) in enumerate(zip(tracks, lines)):
        for plane in stackup.planes_around(track.layer):
            for point, piece in zip(points, under[plane][number]):
                key = (track.net, track.layer, plane)
                if piece >= 0 and seen.setdefault(key, piece) != piece and key not in found:
                    a, b = pieces[plane][seen[key]].net, pieces[plane][piece].net
                    what = f"from {a} to {b}" if a != b else f"between two pieces of {a}"
                    found[key] = f"{track.net} on {track.layer} crosses {what} on {plane}, near ({point[0]:.1f}, {point[1]:.1f})"
    return list(found.values())


def _piece_under(pours: list[Pour], points: NDArray[np.float64]) -> NDArray[np.int64]:
    """Which of the pours each point lies on, -1 for none."""
    under = np.full(len(points), -1)
    for i, pour in enumerate(pours):
        under[inside(pour.outline, points)] = i
    return under
