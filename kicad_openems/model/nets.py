"""Find the nets of a group on the board, and what sits on every pad they touch."""
import re
from dataclasses import dataclass

from ..board import Board, Pad
from ..config import Config, Group, Load, Scenario


@dataclass
class Port:
    """A pad with its load. One of them drives in each run."""
    net: str
    pad: Pad
    load: Load
    drives: bool                     # sits on the part that drives in this scenario

    @property
    def name(self) -> str:
        return f"{short(self.net)}.{self.pad.ref}.{self.pad.number}"


@dataclass
class Driver:
    """What one run excites: a net, or a pair as +1 and -1."""
    name: str
    signs: dict[str, int]            # {net: +1 or -1}


def short(net: str) -> str:
    """/ddr/CH0_DQ0 -> CH0_DQ0"""
    return net.rsplit("/", 1)[-1]


def find_net(board: Board, name: str) -> str:
    """The full net name for a full name or its last part."""
    nets = board.nets()
    if name in nets:
        return name
    matches = [net for net in nets if short(net) == name]
    if len(matches) != 1:
        raise ValueError(f"net {name!r}: {'not on the board' if not matches else f'matches {matches}'}")
    return matches[0]


def drivers_of(board: Board, group: Group) -> list[Driver]:
    singles = [find_net(board, name) for name in group.nets]
    if group.nets_regex:
        singles = [net for net in board.nets() if re.fullmatch(group.nets_regex, short(net))]
        singles.sort(key=lambda net: [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", short(net))])
    drivers = [Driver(short(net), {net: 1}) for net in singles]
    for name, (p, n) in group.pairs.items():
        drivers.append(Driver(name, {find_net(board, p): 1, find_net(board, n): -1}))
    if not drivers:
        raise ValueError(f"no net matches {group.nets_regex!r}")
    return drivers


def ports_of(board: Board, config: Config, drivers: list[Driver], scenario: Scenario, quiet: list[str] | None = None) -> list[Port]:
    """Every pad on the driven nets and on the quiet ones. Parts without a load in the scenario must be resistors to an AC ground."""
    out = []
    driven = [net for driver in drivers for net in driver.signs]
    silent = [find_net(board, name) for name in quiet or []]
    if both := sorted(set(driven) & set(silent)):
        raise ValueError(f"{', '.join(both)}: quiet, and in nets or pairs as well")
    for net in driven + silent:
        pads = [pad for pad in board.pads if pad.net == net]
        if net in driven and scenario.drive not in [pad.ref for pad in pads]:
            raise ValueError(f"{net}: the driving part {scenario.drive} has no pad on this net")
        for pad in pads:
            load = scenario.load(pad.ref, short(net)) or _terminator(board, config, pad)
            out.append(Port(net, pad, load, net in driven and pad.ref == scenario.drive))
    return out


def _terminator(board: Board, config: Config, pad: Pad) -> Load:
    ohm = parse_ohms(board.values.get(pad.ref, ""))
    grounded = any(config.is_ac_ground(other.net) for other in board.pads if other.ref == pad.ref)
    if ohm is None or not grounded:
        raise ValueError(f"{pad.net}: no load for {pad.ref} (value {board.values.get(pad.ref)!r}). Add it to the "
                         "scenario's loads; only resistors to an AC ground are worked out from their value")
    return Load(ohm)


def parse_ohms(value: str) -> float | None:
    """39R, 39, 10k, 4k7, 0R5, "39 1%", "YC124-JR-0739RL (4x 39R)" -> ohms; None if there is no resistance in it."""
    units = {"r": 1.0, "k": 1e3, "m": 1e6}
    if m := re.search(r"(?<![\w.])(\d+)([RkKM])(\d+)(?!\w)", value):
        return float(f"{m[1]}.{m[3]}") * units[m[2].lower()]
    if m := re.search(r"(?<![\w.])(\d+(?:\.\d+)?)\s*(R|k|K|M)(?![A-Za-z])", value):
        return float(m[1]) * units[m[2].lower()]
    if m := re.match(r"\s*(\d+(?:\.\d+)?)\s*(?:ohms?|Ω)?(?:\s|$)", value):
        return float(m[1])
    return None
