"""Read the copper of a KiCad board (v6 or newer). Coordinates are KiCad's: mm, y pointing down."""
import math
import re
from dataclasses import dataclass, field
from pathlib import Path

from .sexpr import Node, child, children, numbers, parse, values

Point = tuple[float, float]


@dataclass
class Track:
    net: str
    layer: str
    width: float
    points: list[Point]              # two for a segment, more for an arc


@dataclass
class Via:
    net: str
    at: Point
    size: float
    ends: tuple[str, str] = ("F.Cu", "B.Cu")     # the outermost copper layers it reaches


@dataclass
class Pour:
    """One piece of filled copper of a zone. Holes are part of the outline, joined to it by a slit of no width."""
    net: str
    layer: str
    outline: list[Point]


@dataclass
class Pad:
    ref: str
    number: str
    net: str
    at: Point
    size: Point
    angle: float
    shape: str
    layer: str

    def outline(self, extra: float = 0.0) -> list[Point]:
        """The copper as a polygon, `extra` mm wider. Round pads are round; every other shape is taken as its rectangle."""
        x, y = self.at
        w, h = self.size[0] + extra, self.size[1] + extra
        if self.shape == "circle":
            return [(x + w / 2 * math.cos(k * math.pi / 8), y + w / 2 * math.sin(k * math.pi / 8)) for k in range(16)]
        c, s = math.cos(math.radians(self.angle)), math.sin(math.radians(self.angle))
        corners = [(-w / 2, -h / 2), (w / 2, -h / 2), (w / 2, h / 2), (-w / 2, h / 2)]
        return [(x + dx * c + dy * s, y - dx * s + dy * c) for dx, dy in corners]


@dataclass
class Layer:
    """One copper or dielectric layer of the stackup."""
    name: str
    copper: bool
    thickness: float                 # mm
    er: float = 1.0
    loss_tangent: float = 0.0


@dataclass
class Board:
    tracks: list[Track] = field(default_factory=list)
    vias: list[Via] = field(default_factory=list)
    pads: list[Pad] = field(default_factory=list)
    pours: list[Pour] = field(default_factory=list)           # empty if the zones were saved without filling them
    values: dict[str, str] = field(default_factory=dict)      # footprint reference -> value
    stackup: list[Layer] = field(default_factory=list)        # top to bottom; empty if the board has none

    def nets(self) -> list[str]:
        return sorted({t.net for t in self.tracks} | {p.net for p in self.pads if p.net})


def load(path: str | Path) -> Board:
    root = parse(Path(path).read_text(encoding="utf-8"))
    if root[0] != "kicad_pcb":
        raise ValueError(f"{path} is not a KiCad board")
    names = {str(net[1]): str(net[2]) for net in children(root, "net") if len(net) > 2}
    board = Board(stackup=_stackup(root))
    for node in children(root, "segment"):
        board.tracks.append(_track(node, names, [_point(node, "start"), _point(node, "end")]))
    for node in children(root, "arc"):
        points = arc_points(_point(node, "start"), _point(node, "mid"), _point(node, "end"))
        board.tracks.append(_track(node, names, points))
    for node in children(root, "via"):
        board.vias.append(Via(_net(node, names), _point(node, "at"), numbers(node, "size")[0], _ends(node)))
    for node in children(root, "zone"):
        for fill in children(node, "filled_polygon"):
            layer = (values(fill, "layer") or values(node, "layer"))[0]
            board.pours.append(Pour(_net(node, names), layer, _outline(fill)))
    for node in children(root, "footprint"):
        _add_footprint(board, node, names)
    return board


def _point(node: Node, name: str) -> Point:
    x, y = numbers(node, name)[:2]
    return x, y


def _ends(via: Node) -> tuple[str, str]:
    layers = values(via, "layers")
    return (layers[0], layers[-1]) if len(layers) > 1 else ("F.Cu", "B.Cu")


def _outline(polygon: Node) -> list[Point]:
    out: list[Point] = []
    for item in child(polygon, "pts") or []:
        if isinstance(item, list) and item[0] == "xy":
            out.append((float(str(item[1])), float(str(item[2]))))
        elif isinstance(item, list) and item[0] == "arc":
            out += arc_points(_point(item, "start"), _point(item, "mid"), _point(item, "end"))
    return out


def _net(node: Node, names: dict[str, str]) -> str:
    """The net name: (net 5 "DQ0") on pads, (net 5) on tracks, or just (net "DQ0") from KiCad 10 on."""
    found = values(node, "net")
    if not found:
        return ""
    return found[1] if len(found) > 1 else names.get(found[0], found[0])


def _track(node: Node, names: dict[str, str], points: list[Point]) -> Track:
    return Track(_net(node, names), values(node, "layer")[0], numbers(node, "width")[0], points)


def _add_footprint(board: Board, node: Node, names: dict[str, str]) -> None:
    x, y, *rest = numbers(node, "at")
    angle = rest[0] if rest else 0.0
    side = values(node, "layer")[0]
    texts = {str(p[1]): str(p[2]) for p in children(node, "property") if len(p) > 2}
    texts |= {str(t[1]).capitalize(): str(t[2]) for t in children(node, "fp_text") if len(t) > 2 and str(t[1]) != "user"}
    ref = texts.get("Reference", "?")
    board.values[ref] = texts.get("Value", "")
    c, s = math.cos(math.radians(angle)), math.sin(math.radians(angle))
    for pad in children(node, "pad"):
        copper = [layer for layer in values(pad, "layers") if layer.endswith(".Cu")]
        if not copper:
            continue                                   # paste or mask only
        px, py, *pad_angle = numbers(pad, "at")
        width, height = numbers(pad, "size")[:2]
        layer = "F.Cu" if "*.Cu" in copper or "F.Cu" in copper else copper[0] if copper[0] != "F&B.Cu" else side
        board.pads.append(Pad(ref, str(pad[1]), _net(pad, names), (x + px * c + py * s, y - px * s + py * c),
                              (width, height), pad_angle[0] if pad_angle else 0.0, str(pad[3]), layer))


def _stackup(root: Node) -> list[Layer]:
    """Copper and dielectric layers from Board Setup > Physical Stackup; mask, paste and silkscreen are left out."""
    setup = child(root, "setup")
    stackup = child(setup, "stackup") if setup else None
    out = []
    for node in children(stackup, "layer") if stackup else []:
        name, kind = str(node[1]), values(node, "type")[0].lower()
        if kind == "copper":
            out.append(Layer(name, True, numbers(node, "thickness")[0]))
        elif re.search(r"core|prepreg|dielectric", kind):
            out.append(Layer(name, False, numbers(node, "thickness")[0], (numbers(node, "epsilon_r") or [4.5])[0],
                             (numbers(node, "loss_tangent") or [0.0])[0]))
    return out


def arc_points(start: Point, mid: Point, end: Point, step: float = 0.02) -> list[Point]:
    """Points along the arc through three points, at most `step` mm apart."""
    (ax, ay), (bx, by), (cx, cy) = start, mid, end
    d = 2 * (ax * (by - cy) + bx * (cy - ay) + cx * (ay - by))
    if abs(d) < 1e-12:
        return [start, end]
    a2, b2, c2 = ax * ax + ay * ay, bx * bx + by * by, cx * cx + cy * cy
    ox = (a2 * (by - cy) + b2 * (cy - ay) + c2 * (ay - by)) / d
    oy = (a2 * (cx - bx) + b2 * (ax - cx) + c2 * (bx - ax)) / d
    radius = math.hypot(ax - ox, ay - oy)
    first, middle, last = (math.atan2(y - oy, x - ox) for x, y in (start, mid, end))
    turn = (last - first) % (2 * math.pi)
    if (middle - first) % (2 * math.pi) > turn:         # the middle point lies the other way round
        turn -= 2 * math.pi
    n = max(2, math.ceil(abs(turn) * radius / step))
    return [(ox + radius * math.cos(first + turn * k / n), oy + radius * math.sin(first + turn * k / n))
            for k in range(n + 1)]
