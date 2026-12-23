"""Heights of the copper layers. The top copper is just below z = 0 and z falls towards the bottom (mm)."""
from dataclasses import dataclass

from .reader import Layer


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
                self.z[layer.name] = z - layer.thickness / 2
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

    def nearest_plane(self, z: float) -> str:
        if not self.planes:
            raise ValueError("planes: at least one copper layer must be a ground plane")
        return min(self.planes, key=lambda name: abs(self.z[name] - z))
