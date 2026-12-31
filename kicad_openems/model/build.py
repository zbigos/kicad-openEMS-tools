"""Build the openEMS model of a group: dielectrics, planes, vias, copper, packages and loads.

Copper has no thickness and is lossless; copper.py makes up for the thickness. Planes are solid sheets, or with
real_planes the filled zones of the board, with a clearance around every via that passes. Each part gets a ground sheet
just above its pads, tied to ground at its ground pads, and every load sits between a pad and that sheet, which is about
where the package really is.
"""
import math
from dataclasses import dataclass
from typing import Any

import numpy as np

from ..board import Board, Pad, Pour, Via
from ..board.stackup import Stackup, level
from ..config import Config
from . import copper
from .geometry import Grid, Region, grid_of, region_of
from .nets import Driver, Port
from .planes import connects, ground_pours, left_out, split_crossings

# Where shapes overlap, the higher priority wins.
DIELECTRIC, RIM, PLANE, ANTIPAD, COPPER, VIA, PACKAGE, PORT = 1, 5, 10, 20, 30, 40, 50, 60
EPS0 = 8.854e-12
LOSS_FREQUENCY = 1e9                 # where the conductivity matches the loss tangent
WAVE_IMPEDANCE = 376.73              # ohm, of free space
RIM_CELLS = 2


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
    pours: list[Pour]                # filled ground copper, with real_planes

    @classmethod
    def plan(cls, config: Config, board: Board, ports: list[Port], loaded: set[str]) -> "Model":
        """`loaded` are the parts with a load in the scenario; the others are terminators."""
        stackup = Stackup(config.stackup or board.stackup, config.planes)
        if config.mesh.via_clearance_mm < 1.5 * config.mesh.xy_mm:
            raise ModelError(f"mesh: via_clearance_mm {config.mesh.via_clearance_mm} needs at least 1.5 cells of xy_mm "
                             f"{config.mesh.xy_mm}, or vias short to the planes")
        terminators = {port.pad.ref for port in ports} - loaded
        region = region_of(board, ports, terminators, config.mesh.margin_mm)
        grounded = {pad.ref for pad in board.pads if config.is_ac_ground(pad.net) and region.contains(pad.at)}
        if floating := sorted({port.pad.ref for port in ports} - grounded):
            raise ModelError(f"{', '.join(floating)}: no ground pad inside the simulated region, so the loads would float. "
                             "Check ac_ground, or raise mesh.margin_mm")
        pours = ground_pours(board, config, region) if config.real_planes else []
        if empty := [name for name in config.planes if config.real_planes and name not in {p.layer for p in pours}]:
            raise ModelError(f"real_planes: no filled ground zone on {', '.join(empty)} here. In KiCad, fill all zones (B) "
                             "and save; or check ac_ground")
        grid = grid_of(region, stackup, config.mesh)
        if config.fields and config.field_cells > (most := min(len(grid.x), len(grid.y))):
            raise ModelError(f"field_cells {config.field_cells} is more than the {most} cells there are")
        return cls(config, board, stackup, ports, region, grid, pours)

    @property
    def nets(self) -> list[str]:
        return list(dict.fromkeys(port.net for port in self.ports))

    @property
    def steps(self) -> int:
        """Timesteps for one driver."""
        return math.ceil(self.config.pulse.time_ns * 1e-9 / self.grid.timestep())

    def fit(self) -> str:
        """How well the most common track fits the mesh: it can only be a whole number of cells wide."""
        lengths: dict[tuple[float, str], float] = {}
        for track in self.board.tracks:
            if track.net in self.nets and track.layer in self.stackup.copper:
                key = (track.width, track.layer)
                lengths[key] = lengths.get(key, 0) + sum(math.dist(a, b) for a, b in zip(track.points, track.points[1:]))
        if not lengths:
            return ""
        width, layer = max(lengths, key=lambda key: lengths[key])
        acts_like = width + self.stackup.widening(layer)
        cells = acts_like / self.config.mesh.xy_mm
        text = f"{width:g} mm tracks on {layer} are {cells:.1f} cells wide"
        if abs(cells - round(cells)) < 0.03 and cells > 1.9:
            return f"{text}, which fits"
        better = max(2, math.ceil(cells))
        return f"{text}; xy_mm {math.floor(1e4 * acts_like / better) / 1e4:.4f} would make it {better}"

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
        if self.config.real_planes:
            out += [f"{net} has copper on a plane layer but is not in ac_ground: it is left out"
                    for net in left_out(self.board, self.config)]
        else:
            out += [f"{crossing}. The model has a solid plane there: set real_planes: true"
                    for crossing in split_crossings(self.board, self.stackup, self.nets)]
        # the pulse itself takes about 1.15 ns at 5 GHz; leave as long again for the board to ring down
        if self.config.pulse.time_ns < (shortest := 11.5 / self.config.pulse.fmax_ghz):
            out.append(f"time_ns {self.config.pulse.time_ns} is short for a pulse of {self.config.pulse.fmax_ghz} GHz; "
                       f"use {shortest:.1f} or more")
        return out


def build(model: Model, drivers: list[Driver]) -> Any:
    """The openEMS simulation that excites `drivers` one after the other, `pulse.time_ns` apart."""
    from CSXCAD import ContinuousStructure
    from openEMS import openEMS

    fdtd = openEMS(NrTS=10**9, EndCriteria=0)         # SetMaxTime ends it; the timestep is only known later
    assemble(model, drivers, ContinuousStructure(), fdtd)
    return fdtd


def assemble(model: Model, drivers: list[Driver], csx: Any, fdtd: Any) -> None:
    """Everything that openEMS is told. fingerprint.py calls this too, with objects that only take notes."""
    if off := [name for name, z in model.stackup.z.items() if z not in model.grid.z.tolist()]:
        raise ModelError(f"{', '.join(off)}: not on a mesh line, so openEMS would leave out the copper")
    lines = csx.GetGrid()
    lines.SetDeltaUnit(1e-3)
    for axis, values in zip("xyz", (model.grid.x, model.grid.y, model.grid.z)):
        lines.SetLines(axis, values)
    _add_dielectrics(csx, model)
    _add_rim(csx, model)
    if model.config.real_planes:
        _add_ground_copper(csx, model)
    _add_vias(csx, model)
    _add_copper(csx, model)
    sheets = _add_packages(csx, model)
    if model.config.fields:
        r = model.region
        for layer, (z, _) in model.field_heights().items():
            csx.AddDump(f"Ez_{layer}", dump_type=0, file_type=1).AddBox([r.x0, r.y0, z], [r.x1, r.y1, z])

    pulse = model.config.pulse
    total = (pulse.max_ns or len(drivers) * pulse.time_ns) * 1e-9          # with max_ns, schedule.py ends it once it is quiet
    fdtd.SetCSX(csx)
    fdtd.SetGaussExcite(pulse.fmax_ghz * 0.5e9, pulse.fmax_ghz * 0.5e9)
    fdtd.SetBoundaryCond(["PMC"] * 4 + ["PEC"] * 2)          # see _add_rim
    fdtd.SetMaxTime(total)
    fdtd.SetOverSampling(8)
    _add_ports(fdtd, model, drivers, sheets)


def _add_dielectrics(csx: Any, model: Model) -> None:
    r, stackup = model.region, model.stackup
    for slab in stackup.slabs:
        kappa = 2 * math.pi * LOSS_FREQUENCY * EPS0 * slab.er * slab.loss_tangent
        material = csx.AddMaterial(f"dielectric_{slab.name}", epsilon=slab.er, kappa=kappa)
        material.AddBox([r.x0, r.y0, slab.top], [r.x1, r.y1, slab.bottom], priority=DIELECTRIC)
    for name in [] if model.config.real_planes else stackup.planes:
        z = stackup.z[name]
        csx.AddMetal(f"plane_{name}").AddBox([r.x0, r.y0, z], [r.x1, r.y1, z], priority=PLANE)


def _add_rim(csx: Any, model: Model) -> None:
    """End the board in its own wave impedance, like a trace in a resistor: what runs between the planes leaves, as if they went on.

    Metal walls throw it back, and the board rings at a few GHz for many ns. The absorbing walls of openEMS blow up where they touch
    planes. This is a thin sheet of 377 ohm / sqrt(er) per square, and behind it a wall that lets no current pass."""
    x, y, stackup = model.grid.x, model.grid.y, model.stackup
    depth = RIM_CELLS * model.config.mesh.xy_mm * 1e-3
    ring = [((x[0], y[0]), (x[RIM_CELLS], y[-1])), ((x[-1 - RIM_CELLS], y[0]), (x[-1], y[-1])),
            ((x[0], y[0]), (x[-1], y[RIM_CELLS])), ((x[0], y[-1 - RIM_CELLS]), (x[-1], y[-1]))]
    bottom, top = sorted((float(model.grid.z[0]), float(model.grid.z[-1])))
    layers = [(slab.name, slab.er, slab.top, slab.bottom) for slab in stackup.slabs]
    layers += [("air_above", 1.0, top, stackup.top), ("air_below", 1.0, stackup.bottom, bottom)]
    for name, er, upper, lower in layers:
        sheet = csx.AddMaterial(f"rim_{name}", epsilon=er, kappa=math.sqrt(er) / WAVE_IMPEDANCE / depth)
        for a, b in ring:
            sheet.AddBox([*a, upper], [*b, lower], priority=RIM)


def _add_ground_copper(csx: Any, model: Model) -> None:
    """Zones, tracks and pads of the AC-ground nets as they are on the board. Decoupling capacitors join their pads."""
    metal, z, is_ground = csx.AddMetal("ground"), model.stackup.z, model.config.is_ac_ground
    copper.draw_pours(metal, model.pours, model.stackup, model.grid, PLANE)
    sheets = copper.traces(model.board, model.stackup, model.grid, model.region, is_ground)
    for layer, nodes in [(layer, nodes) for (_, layer), nodes in sheets.items()] + copper.capacitors(
            model.board, model.grid, model.region, is_ground):
        copper.draw(metal, nodes, model.grid, z[layer], COPPER)


def _add_vias(csx: Any, model: Model) -> None:
    """Every via between the layers it really joins, with a clearance in each plane that it passes but does not touch."""
    stackup, pours = model.stackup, model.pours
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
            layers = stackup.between(via.ends)
            metal.AddCylinder([*via.at, stackup.z[layers[0]]], [*via.at, stackup.z[layers[-1]]], via.size / 2, priority=VIA)
    clearances: dict[str, list[Via]] = {}
    for via in signal + (ground if model.config.real_planes else []):
        for name in stackup.between(via.ends):
            if name in stackup.planes and (via.net in model.nets or not connects(via, name, pours)):
                clearances.setdefault(name, []).append(via)
    for name, vias in clearances.items():
        clearance = csx.AddMaterial(f"antipad_{name}", epsilon=stackup.er_at(name))
        z = stackup.z[name]
        for via in vias:
            radius = via.size / 2 + model.config.mesh.via_clearance_mm
            clearance.AddCylinder([*via.at, z - 1e-4], [*via.at, z + 1e-4], radius, priority=ANTIPAD)


def _add_copper(csx: Any, model: Model) -> None:
    sheets = copper.traces(model.board, model.stackup, model.grid, model.region, lambda net: net in model.nets)
    if shorts := copper.touching(sheets):
        raise ModelError(f"the mesh is too coarse to keep these nets apart: {'; '.join(shorts)}. Use a smaller mesh.xy_mm")
    metal = {net: csx.AddMetal(f"net_{i}") for i, net in enumerate(model.nets)}
    for (net, layer), nodes in sheets.items():
        copper.draw(metal[net], nodes, model.grid, model.stackup.z[layer], COPPER)


def _add_packages(csx: Any, model: Model) -> dict[str, float]:
    """A ground sheet per part. Returns {reference: height of its sheet}."""
    mesh, stackup, step = model.config.mesh, model.stackup, model.config.mesh.xy_mm
    out = {}
    for ref in dict.fromkeys(port.pad.ref for port in model.ports):
        pads = [pad for pad in model.board.pads if pad.ref == ref and model.region.contains(pad.at)]
        on_top = _is_on_top(pads, stackup)
        surface = stackup.top if on_top else stackup.bottom
        z = level(surface + mesh.package_mm * (1 if on_top else -1))
        # real planes are reached through the pad's own tracks and vias
        ground_z = surface if model.config.real_planes else stackup.z[stackup.nearest_plane(surface)]
        ground = [pad for pad in pads if model.config.is_ac_ground(pad.net)]
        sheet = csx.AddMetal(f"package_{ref}")
        xs, ys = zip(*(pad.at for pad in pads))
        r = model.region
        sheet.AddBox([max(r.x0, min(xs) - 0.3), max(r.y0, min(ys) - 0.3), z],
                     [min(r.x1, max(xs) + 0.3), min(r.y1, max(ys) + 0.3), z], priority=PACKAGE)
        for pad in ground:
            x, y = pad.at
            sheet.AddBox([x - step, y - step, z], [x + step, y + step, ground_z], priority=PACKAGE)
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
