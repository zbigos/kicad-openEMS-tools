"""Heights of the copper layers. The top copper is just below z = 0 and z falls towards the bottom (mm)."""
from dataclasses import dataclass

from .reader import Layer


def level(z: float) -> float:
    """A height as it is used everywhere. openEMS silently drops flat copper that is off its mesh line by even the last
    digit of a float, so shapes and mesh lines both have to come through here."""
    return round(float(z), 5)


@dataclass
class Slab:
    """The dielectric between two copper layers, from one copper centre to the next."""
    name: str
    top: float
    bottom: float
    er: float
    loss_tangent: float


class Stackup:
    def __init__(self, layers: list[Layer], planes: list[str]) -> None:
        self.copper = [layer.name for layer in layers if layer.copper]
        if len(self.copper) < 2:
            raise ValueError("no stackup: define it in KiCad (Board Setup > Physical Stackup) or in the config")
        if unknown := [name for name in planes if name not in self.copper]:
            raise ValueError(f"planes: no copper layer {unknown}; the board has {self.copper}")
        self.planes = planes
        self.z: dict[str, float] = {}
        z = 0.0
        for layer in layers:
            if layer.copper:
                self.z[layer.name] = level(z - layer.thickness / 2)
            z -= layer.thickness
        self.slabs = [self._slab(layers, a, b) for a, b in zip(self.copper, self.copper[1:])]

    def _slab(self, layers: list[Layer], upper: str, lower: str) -> Slab:
        """KiCad allows several dielectrics between two copper layers: they are averaged by thickness, in series."""
        names = [layer.name for layer in layers]
        between = layers[names.index(upper) + 1:names.index(lower)]
        height = sum(layer.thickness for layer in between)
        if height <= 0:
            raise ValueError(f"stackup: no dielectric between {upper} and {lower}")
        er = height / sum(layer.thickness / layer.er for layer in between)
        loss = sum(layer.loss_tangent * layer.thickness for layer in between) / height
        return Slab(f"{upper}-{lower}", self.z[upper], self.z[lower], er, loss)

    @property
    def top(self) -> float:
        return self.z[self.copper[0]]

    @property
    def bottom(self) -> float:
        return self.z[self.copper[-1]]

    def er_at(self, layer: str) -> float:
        """Average of the dielectrics that touch a copper layer."""
        z = self.z[layer]
        touching = [slab.er for slab in self.slabs if z in (slab.top, slab.bottom)]
        return sum(touching) / len(touching)

    def between(self, ends: tuple[str, str]) -> list[str]:
        """The copper layers from one to another, both included."""
        if unknown := [name for name in ends if name not in self.copper]:
            raise ValueError(f"a via ends on {unknown[0]}, which is not in the stackup")
        first, last = sorted(self.copper.index(name) for name in ends)
        return self.copper[first:last + 1]

    def planes_around(self, layer: str) -> list[str]:
        """The next plane above and below a layer, as far as there are any."""
        i = self.copper.index(layer)
        above = [name for name in self.copper[:i] if name in self.planes][-1:]
        return above + [name for name in self.copper[i + 1:] if name in self.planes][:1]

    def nearest_plane(self, z: float) -> str:
        if not self.planes:
            raise ValueError("planes: at least one copper layer must be a ground plane")
        return min(self.planes, key=lambda name: abs(self.z[name] - z))
