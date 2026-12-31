"""The YAML file that says what to simulate. docs/config.md describes every key."""
import re
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any, TypeVar

import yaml

from .board import Layer

T = TypeVar("T")


@dataclass
class Load:
    """What hangs on a pad, between it and its package's ground: a resistor with a capacitor across it."""
    ohm: float
    pf: float = 0.0


@dataclass
class Scenario:
    """Which part drives, and what every part looks like meanwhile."""
    drive: str
    loads: dict[str, Load]
    net_loads: dict[str, dict[str, Load]] = field(default_factory=dict)     # {regex: loads} for nets where a part looks different

    def load(self, ref: str, net: str) -> Load | None:
        """`net` without its sheets. The first expression that matches and has the part counts."""
        for pattern, loads in self.net_loads.items():
            if ref in loads and re.fullmatch(pattern, net):
                return loads[ref]
        return self.loads.get(ref)

    def refs(self) -> set[str]:
        """All parts with a load."""
        return set(self.loads).union(*self.net_loads.values())


@dataclass
class Group:
    """Nets that are simulated together."""
    scenarios: dict[str, Scenario]
    nets: list[str] = field(default_factory=list)              # names; or
    nets_regex: str | None = None
    pairs: dict[str, list[str]] = field(default_factory=dict)  # {name: [P net, N net]}, driven differentially
    quiet: list[str] = field(default_factory=list)             # names: in the model, but nothing drives them


@dataclass
class Mesh:
    xy_mm: float = 0.04
    dielectric_cells: int = 3
    air_mm: float = 0.4
    margin_mm: float = 1.0
    via_clearance_mm: float = 0.1     # gap between a signal via and the planes it passes
    package_mm: float = 0.15          # height of a package's ground sheet above its pads


@dataclass
class Pulse:
    fmax_ghz: float = 5.0
    time_ns: float = 2.5              # simulated for each driver
    max_ns: float | None = None       # go on until the nets are quiet, at most so long. Every driver gets a simulation of its own


@dataclass
class Neighbours:
    """When a signal outside a group is close enough to it to be reported."""
    gap_mm: float = 0.5
    length_mm: float = 1.0
    ignore: str | None = None         # regex: nets that somebody has decided do not matter


@dataclass
class Archive:
    dir: str | None = None            # move a zip of every finished run here
    remove_local: bool = False        # then delete the raw files


@dataclass
class Config:
    board: Path
    planes: list[str]                 # copper layers that are solid ground
    ac_ground: str                    # regex: nets that are ground for AC, such as supplies
    groups: dict[str, Group]
    stackup: list[Layer] = field(default_factory=list)         # empty: take it from the board
    mesh: Mesh = field(default_factory=Mesh)
    pulse: Pulse = field(default_factory=Pulse)
    neighbours: Neighbours = field(default_factory=Neighbours)
    archive: Archive = field(default_factory=Archive)
    work_dir: Path = Path("work")
    fields: bool = False              # also record the field under each signal layer
    real_planes: bool = False         # the board's filled zones instead of solid sheets
    field_cells: int = 1              # average the recorded field over this many cells each way
    batch: int = 0                    # drivers that share one operator build; 0 = all of a scenario

    def is_ac_ground(self, net: str) -> bool:
        return bool(net) and re.fullmatch(self.ac_ground, net) is not None


def load(path: str | Path) -> Config:
    """Paths in the file are relative to the file."""
    path = Path(path)
    try:
        raw = yaml.safe_load(path.read_text())
    except yaml.YAMLError as e:
        raise ValueError(f"{path} is not valid YAML: {e}") from e
    config = _build(Config, raw, str(path))
    config.board = path.parent / config.board
    config.work_dir = path.parent / config.work_dir
    config.mesh = _build(Mesh, config.mesh, "mesh")
    config.pulse = _build(Pulse, config.pulse, "pulse")
    config.neighbours = _build(Neighbours, config.neighbours, "neighbours")
    config.archive = _build(Archive, config.archive, "archive")
    config.stackup = [_build(Layer, layer, f"stackup[{i}]") for i, layer in enumerate(config.stackup)]
    config.groups = {name: _group(name, group) for name, group in _mapping(config.groups, "groups").items()}
    if config.pulse.max_ns is not None and config.pulse.max_ns < config.pulse.time_ns:
        raise ValueError("pulse.max_ns must not be below time_ns, the shortest time")
    if config.pulse.max_ns is not None and config.fields:
        raise ValueError("pulse.max_ns does not go with fields: all films have the same length")
    if config.field_cells < 1:
        raise ValueError("field_cells must be 1 or more")
    try:
        name = "ac_ground"
        re.compile(config.ac_ground)
        name = "neighbours.ignore"
        re.compile(config.neighbours.ignore or "")
    except re.error as e:
        raise ValueError(f"{name} is not a valid regular expression: {e}") from e
    return config


def _group(name: str, raw: Any) -> Group:
    group = _build(Group, raw, f"groups.{name}")
    if bool(group.nets) == bool(group.nets_regex) and not group.pairs:
        raise ValueError(f"groups.{name}: set nets or nets_regex")
    for pair, nets in group.pairs.items():
        if not isinstance(nets, list) or len(nets) != 2:
            raise ValueError(f"groups.{name}.pairs.{pair}: give the P and the N net")
    scenarios = _mapping(group.scenarios, f"groups.{name}.scenarios")
    group.scenarios = {key: _scenario(f"groups.{name}.scenarios.{key}", value) for key, value in scenarios.items()}
    return group


def _scenario(where: str, raw: Any) -> Scenario:
    scenario = _build(Scenario, raw, where)
    loads = _mapping(scenario.loads, f"{where}.loads")
    scenario.loads = {ref: _build(Load, load, f"{where}.loads.{ref}") for ref, load in loads.items()}
    if scenario.net_loads:
        for pattern, some in _mapping(scenario.net_loads, f"{where}.net_loads").items():
            here = f"{where}.net_loads.{pattern}"
            try:
                re.compile(pattern)
            except re.error as e:
                raise ValueError(f"{here} is not a valid regular expression: {e}") from e
            scenario.net_loads[pattern] = {ref: _build(Load, load, f"{here}.{ref}") for ref, load in _mapping(some, here).items()}
    if scenario.drive not in scenario.loads:
        raise ValueError(f"{where}: loads needs an entry for the driving part {scenario.drive}")
    every = [*scenario.loads.items(), *(one for some in scenario.net_loads.values() for one in some.items())]
    if bad := [ref for ref, load in every if load.ohm <= 0]:
        raise ValueError(f"{where}: ohm must be above 0 for {bad}")
    return scenario


def _mapping(value: Any, where: str) -> dict[str, Any]:
    if not isinstance(value, dict) or not value:
        raise ValueError(f"{where}: expected a mapping with at least one entry")
    return value


def _build(cls: type[T], raw: Any, where: str) -> T:
    """A dataclass from a mapping, refusing keys it does not have. Defaults that are already built pass through."""
    if isinstance(raw, cls):
        return raw
    if not isinstance(raw, dict):
        raise ValueError(f"{where}: expected a mapping, not {raw!r}")
    known = [f.name for f in fields(cls)]                        # type: ignore[arg-type]
    if unknown := sorted(str(key) for key in raw if key not in known):
        raise ValueError(f"{where}: unknown key(s) {unknown}; allowed: {known}")
    try:
        return cls(**raw)
    except TypeError as e:
        raise ValueError(f"{where}: {str(e).split('__init__() ')[-1]}") from e
