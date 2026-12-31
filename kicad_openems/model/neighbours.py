"""Signals next to a group that are not in it. Their crosstalk is missing from the results, and nothing else would tell."""
import re
from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

from ..board import Track
from .build import Model
from .nets import short

STEP = 0.05                          # mm between the points that are compared


@dataclass
class Neighbour:
    net: str
    next_to: str                     # the net of the group that it comes closest to
    layer: str
    gap_mm: float                    # smallest distance, copper to copper
    length_mm: float                 # how much of it is closer than neighbours.gap_mm

    def __str__(self) -> str:
        return f"{short(self.net)} runs {self.length_mm:.1f} mm next to {short(self.next_to)} on {self.layer}, {self.gap_mm:.2f} mm away"


def neighbours(model: Model) -> list[Neighbour]:
    """Tracks of other nets that are close for long enough, by `neighbours` in the config. The longest first.

    Ground for AC does not count, nor what a plane lies between."""
    config, stackup, group = model.config, model.stackup, set(model.nets)
    limit = config.neighbours
    ours = [(track, _points(track)) for track in model.board.tracks if track.net in group and track.layer in stackup.copper]
    found: dict[str, Neighbour] = {}
    for track in model.board.tracks:
        if (track.net in group or not track.net or track.layer not in stackup.copper or config.is_ac_ground(track.net)
                or (limit.ignore and re.fullmatch(limit.ignore, short(track.net)))):
            continue
        points = _points(track)
        reach = limit.gap_mm + track.width / 2
        nearest, next_to = np.full(len(points), np.inf), ""
        for other, line in ours:
            height = _between(model, track.layer, other.layer)
            if height is None or height > limit.gap_mm:
                continue
            far = reach + other.width / 2
            line = line[((line > points.min(0) - far) & (line < points.max(0) + far)).all(1)]
            if not len(line):
                continue
            beside = np.linalg.norm(points[:, None] - line[None], axis=2).min(1) - (track.width + other.width) / 2
            gap = np.hypot(np.maximum(beside, 0), height)
            if gap.min() < nearest.min():
                next_to = other.net
            nearest = np.minimum(nearest, gap)
        close = nearest < limit.gap_mm
        if close.any():
            length = float(close.mean()) * track_length(track)
            best = found.setdefault(track.net, Neighbour(track.net, next_to, track.layer, np.inf, 0.0))
            best.length_mm += length
            if nearest.min() < best.gap_mm:
                best.gap_mm, best.next_to, best.layer = float(nearest.min()), next_to, track.layer
    return sorted((one for one in found.values() if one.length_mm >= limit.length_mm), key=lambda one: -one.length_mm)


def _between(model: Model, a: str, b: str) -> float | None:
    """Height between two layers, or None if a plane shields one from the other."""
    z, planes = model.stackup.z, model.stackup.planes
    low, high = sorted((z[a], z[b]))
    if a in planes or b in planes:
        return None if a != b else 0.0
    return None if any(low < z[plane] < high for plane in planes) else high - low


def track_length(track: Track) -> float:
    return float(np.linalg.norm(np.diff(np.array(track.points), axis=0), axis=1).sum())


def _points(track: Track) -> NDArray[np.float64]:
    pieces = []
    for a, b in zip(track.points, track.points[1:]):
        pieces.append(np.linspace(a, b, max(2, int(np.hypot(b[0] - a[0], b[1] - a[1]) / STEP) + 2)))
    return np.concatenate(pieces)
