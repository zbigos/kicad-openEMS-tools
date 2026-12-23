"""Build the openEMS model of a group: dielectrics, planes, vias, copper, packages and loads.

Copper has no thickness and is lossless. Planes are solid sheets with a clearance around every signal via. Each part gets
a ground sheet just above its pads, tied to the nearest plane at its ground pads, and every load sits between a
pad and that sheet, which is about where the package really is.
"""
import math
from dataclasses import dataclass
from typing import Any

import numpy as np

from ..board import Board, Pad, Point
from ..board.stackup import Stackup
from ..config import Config
from .geometry import Grid, Region, grid_of, octagon, region_of, strip
from .nets import Driver, Port

# Where shapes overlap, the higher priority wins.
DIELECTRIC, PLANE, ANTIPAD, COPPER, VIA, PACKAGE, PORT = 1, 10, 20, 30, 40, 50, 60
EPS0 = 8.854e-12
LOSS_FREQUENCY = 1e9                 # where the conductivity matches the loss tangent


class ModelError(ValueError):
    """The board cannot be modelled as asked."""


@dataclass
class Model:
    """What to build, before openEMS is involved."""
    config: Config
    board: Board
    stackup: Stackup
    ports: list[Port]
    region: Region
    grid: Grid

    @classmethod
    def plan(cls, config: Config, board: Board, ports: list[Port], loaded: set[str]) -> "Model":
        """`loaded` are the parts with a load in the scenario; the others are terminators."""
        stackup = Stackup(config.stackup or board.stackup, config.planes)
        if config.mesh.via_clearance_mm < 1.5 * config.mesh.xy_mm:
            raise ModelError(f"mesh: via_clearance_mm {config.mesh.via_clearance_mm} needs at least 1.5 cells of xy_mm "
                             f"{config.mesh.xy_mm}, or vias short to the planes")
        terminators = {port.pad.ref for port in ports} - loaded
        region = region_of(board, ports, terminators, config.mesh.margin_mm)
        return cls(config, board, stackup, ports, region, grid_of(region, stackup, config.mesh))

    @property
    def nets(self) -> list[str]:
        return list(dict.fromkeys(port.net for port in self.ports))

    @property
    def steps(self) -> int:
        """Timesteps for one driver."""
        return math.ceil(self.config.pulse.time_ns * 1e-9 / self.grid.timestep())

    def field_heights(self) -> dict[str, tuple[float, str]]:
        """{signal layer with copper of the nets: (mesh line halfway to its nearest plane, that plane)}"""
        used = {track.layer for track in self.board.tracks if track.net in self.nets} | {p.pad.layer for p in self.ports}
        out = {}
        for layer in (name for name in self.stackup.copper if name in used and name not in self.stackup.planes):
            plane = self.stackup.nearest_plane(self.stackup.z[layer])
            middle = (self.stackup.z[layer] + self.stackup.z[plane]) / 2
            out[layer] = (float(self.grid.z[np.argmin(np.abs(self.grid.z - middle))]), plane)
        return out

    def warnings(self) -> list[str]:
        out = []
        width = min((t.width for t in self.board.tracks if t.net in self.nets), default=math.inf)
        if width < 2 * self.config.mesh.xy_mm:
            out.append(f"the narrowest track is {width} mm, under two mesh cells: it may break up. "
                       f"Use xy_mm {width / 2:.3f} or less")
        # the pulse itself takes about 1.15 ns at 5 GHz; leave as long again for the board to ring down
        if self.config.pulse.time_ns < (shortest := 11.5 / self.config.pulse.fmax_ghz):
            out.append(f"time_ns {self.config.pulse.time_ns} is short for a pulse of {self.config.pulse.fmax_ghz} GHz; "
                       f"use {shortest:.1f} or more")
        return out


def build(model: Model, drivers: list[Driver]) -> Any:
    """The openEMS simulation that excites `drivers` one after the other, `pulse.time_ns` apart."""
    from CSXCAD import ContinuousStructure
    from openEMS import openEMS

    csx = ContinuousStructure()
    lines = csx.GetGrid()
    lines.SetDeltaUnit(1e-3)
    for axis, values in zip("xyz", (model.grid.x, model.grid.y, model.grid.z)):
        lines.SetLines(axis, values)
    _add_dielectrics(csx, model)
    _add_vias(csx, model)
    _add_copper(csx, model)
    sheets = _add_packages(csx, model)
    if model.config.fields:
        r = model.region
        for layer, (z, _) in model.field_heights().items():
            csx.AddDump(f"Ez_{layer}", dump_type=0, file_type=1).AddBox([r.x0, r.y0, z], [r.x1, r.y1, z])

    pulse = model.config.pulse
    total = len(drivers) * pulse.time_ns * 1e-9
    fdtd = openEMS(NrTS=int(1.2 * len(drivers) * model.steps) + 100, EndCriteria=0)
    fdtd.SetCSX(csx)
    fdtd.SetGaussExcite(pulse.fmax_ghz * 0.5e9, pulse.fmax_ghz * 0.5e9)
    fdtd.SetBoundaryCond(["PEC"] * 6)
    fdtd.SetMaxTime(total)
    fdtd.SetOverSampling(8)
    _add_ports(fdtd, model, drivers, sheets)
    return fdtd


def _add_dielectrics(csx: Any, model: Model) -> None:
    r, stackup = model.region, model.stackup
    for slab in stackup.slabs:
        kappa = 2 * math.pi * LOSS_FREQUENCY * EPS0 * slab.er * slab.loss_tangent
        material = csx.AddMaterial(f"dielectric_{slab.name}", epsilon=slab.er, kappa=kappa)
        material.AddBox([r.x0, r.y0, slab.top], [r.x1, r.y1, slab.bottom], priority=DIELECTRIC)
    for name in stackup.planes:
        z = stackup.z[name]
        csx.AddMetal(f"plane_{name}").AddBox([r.x0, r.y0, z], [r.x1, r.y1, z], priority=PLANE)


def _add_vias(csx: Any, model: Model) -> None:
    """Signal vias pass through clearances in the planes; AC-ground vias tie the planes together."""
    stackup = model.stackup
    signal, ground = [], []
    for via in model.board.vias:
        if model.region.contains(via.at):
            if via.net in model.nets:
                signal.append(via)
            elif model.config.is_ac_ground(via.net):
                ground.append(via)
    for name, vias in (("vias_signal", signal), ("vias_ground", ground)):
        if not vias:
            continue
        metal = csx.AddMetal(name)
        for via in vias:
            metal.AddCylinder([*via.at, stackup.top], [*via.at, stackup.bottom], via.size / 2, priority=VIA)
    for name in stackup.planes if signal else []:
        clearance = csx.AddMaterial(f"antipad_{name}", epsilon=stackup.er_at(name))
        z = stackup.z[name]
        for via in signal:
            radius = via.size / 2 + model.config.mesh.via_clearance_mm
            clearance.AddCylinder([*via.at, z - 1e-4], [*via.at, z + 1e-4], radius, priority=ANTIPAD)


def _add_copper(csx: Any, model: Model) -> None:
    metal = {net: csx.AddMetal(f"net_{i}") for i, net in enumerate(model.nets)}

    def add(net: str, layer: str, outline: list[Point]) -> None:
        if layer not in model.stackup.z:
            raise ModelError(f"{net}: layer {layer} is not in the stackup")
        metal[net].AddPolygon(np.array(outline).T, norm_dir="z", elevation=model.stackup.z[layer], priority=COPPER)

    for track in model.board.tracks:
        if track.net not in metal:
            continue
        for a, b in zip(track.points, track.points[1:]):
            add(track.net, track.layer, strip(a, b, track.width))
        for point in track.points:
            add(track.net, track.layer, octagon(point, track.width / 2))
    for pad in model.board.pads:
        if pad.net in metal:
            add(pad.net, pad.layer, pad.outline())


def _add_packages(csx: Any, model: Model) -> dict[str, float]:
    """A ground sheet per part. Returns {reference: height of its sheet}."""
    mesh, stackup, step = model.config.mesh, model.stackup, model.config.mesh.xy_mm
    out = {}
    for ref in dict.fromkeys(port.pad.ref for port in model.ports):
        pads = [pad for pad in model.board.pads if pad.ref == ref and model.region.contains(pad.at)]
        on_top = _is_on_top(pads, stackup)
        surface = stackup.top if on_top else stackup.bottom
        z = surface + mesh.package_mm * (1 if on_top else -1)
        plane = stackup.z[stackup.nearest_plane(surface)]
        ground = [pad for pad in pads if model.config.is_ac_ground(pad.net)]
        if not ground:
            raise ModelError(f"{ref} has no ground pad inside the simulated region, so its loads would float. "
                             "Check ac_ground, or raise mesh.margin_mm")
        sheet = csx.AddMetal(f"package_{ref}")
        xs, ys = zip(*(pad.at for pad in pads))
        r = model.region
        sheet.AddBox([max(r.x0, min(xs) - 0.3), max(r.y0, min(ys) - 0.3), z],
                     [min(r.x1, max(xs) + 0.3), min(r.y1, max(ys) + 0.3), z], priority=PACKAGE)
        for pad in ground:
            x, y = pad.at
            sheet.AddBox([x - step, y - step, z], [x + step, y + step, plane], priority=PACKAGE)
        out[ref] = z
    return out


def _is_on_top(pads: list[Pad], stackup: Stackup) -> bool:
    return pads[0].layer != stackup.copper[-1]


def _add_ports(fdtd: Any, model: Model, drivers: list[Driver], sheets: dict[str, float]) -> None:
    """One lumped port per pad, in the order of model.ports. A driving port waits for its turn."""
    half = model.config.mesh.xy_mm / 2
    turn = {net: (i, sign) for i, driver in enumerate(drivers) for net, sign in driver.signs.items()}
    for number, port in enumerate(model.ports):
        x, y = port.pad.at
        order, sign = turn.get(port.net, (0, 0)) if port.drives else (0, 0)
        lumped = fdtd.AddLumpedPort(number, port.load.ohm,
                                    [x - half, y - half, model.stackup.z[port.pad.layer]],
                                    [x + half, y + half, sheets[port.pad.ref]], "z", excite=sign,
                                    delay=order * model.config.pulse.time_ns * 1e-9, priority=PORT)
        if port.load.pf:
            lumped.port_props[0].SetCapacity(port.load.pf * 1e-12)
