"""Flat copper: tracks, pads and zones, snapped to the mesh and handed to openEMS as boxes."""
import re
from collections.abc import Callable
from typing import Any

import numpy as np
from numpy.typing import NDArray

from ..board import Board, Pad, Point, Pour
from ..board.stackup import Stackup
from .geometry import Grid, Region, boxes, octagon, raster, strip

Nodes = NDArray[np.bool_]
Sheets = dict[tuple[str, str], Nodes]          # {(net, layer): the mesh nodes in its copper}


def traces(board: Board, stackup: Stackup, grid: Grid, region: Region, wanted: Callable[[str], bool]) -> Sheets:
    """Tracks and pads of the wanted nets, widened for the thickness that copper does not have in the model."""
    out: Sheets = {}

    def add(net: str, layer: str, outline: list[Point]) -> None:
        nodes = out.setdefault((net, layer), np.zeros((len(grid.y), len(grid.x)), bool))
        nodes |= raster(outline, grid)

    # No allowance for the mesh: a strip acts as if it reached half a cell past its outer lines on both sides, so n lines
    # are n cells wide, which is what snapping gives on average. examples/impedance checks this.
    extra = {layer: stackup.widening(layer) for layer in stackup.copper}
    for track in board.tracks:
        if wanted(track.net) and any(region.contains(point) for point in track.points):
            width = track.width + _of(extra, track.layer, track.net)
            for a, b in zip(track.points, track.points[1:]):
                add(track.net, track.layer, strip(a, b, width))
            for point in track.points:
                add(track.net, track.layer, octagon(point, width / 2))
    for pad in board.pads:
        if wanted(pad.net) and region.contains(pad.at):
            add(pad.net, pad.layer, pad.outline(_of(extra, pad.layer, pad.net)))
    return out


def _of(extra: dict[str, float], layer: str, net: str) -> float:
    if layer not in extra:
        raise ValueError(f"{net}: layer {layer} is not in the stackup")
    return extra[layer]


def touching(sheets: Sheets) -> list[str]:
    """Pairs of nets that share a mesh node, so that they would be shorted."""
    items = list(sheets.items())
    return sorted({f"{a} and {b} on {layer}" for i, ((a, layer), one) in enumerate(items)
                   for (b, other), two in items[i + 1:] if layer == other and (one & two).any()})


def capacitors(board: Board, grid: Grid, region: Region, is_ground: Callable[[str], bool]) -> list[tuple[str, Nodes]]:
    """(layer, nodes) of a strip across every capacitor between two AC-ground nets."""
    parts: dict[str, list[Pad]] = {}
    for pad in board.pads:
        if region.contains(pad.at):
            parts.setdefault(pad.ref, []).append(pad)
    return [(pads[0].layer, raster(strip(pads[0].at, pads[1].at, min(pads[0].size)), grid)) for ref, pads in parts.items()
            if re.match(r"C\d", ref) and len(pads) == 2 and all(is_ground(pad.net) for pad in pads)]


def draw(metal: Any, nodes: Nodes, grid: Grid, z: float, priority: int) -> None:
    for x0, x1, y0, y1 in boxes(nodes):
        metal.AddBox([grid.x[x0], grid.y[y0], z], [grid.x[x1], grid.y[y1], z], priority=priority)


def draw_pours(metal: Any, pours: list[Pour], stackup: Stackup, grid: Grid, priority: int) -> None:
    """Each piece on its own, so that narrow gaps between two pieces stay open."""
    for pour in pours:
        if pour.layer in stackup.z:
            draw(metal, raster(pour.outline, grid), grid, stackup.z[pour.layer], priority)
