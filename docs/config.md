# Config reference

One YAML file. Unknown keys are errors. Paths are relative to the file.

| Key | Default | Meaning |
|---|---|---|
| `board` | required | the `.kicad_pcb` file |
| `planes` | required | copper layers that are solid ground |
| `ac_ground` | required | regular expression for nets that are ground for AC. It has to match the whole net name |
| `groups` | required | the nets to simulate, below |
| `stackup` | from the board | list of layers from top to bottom, below |
| `work_dir` | `work` | where results go |
| `real_planes` | false | use the filled zones of the board instead of solid planes, below |
| `fields` | false | also save the field under every signal layer, below |
| `field_cells` | 1 | average the saved field over this many cells each way. `--field-cells N` does the same |
| `batch` | 0 | drivers that share one operator build. 0 is all of a scenario, 1 is none shared. If the solver crashes, only the driver it was on and those after it are lost |

## groups

| Key | Meaning |
|---|---|
| `nets` | list of nets. The last part of the name is enough: `DQ0` for `/ddr/DQ0` |
| `nets_regex` | regular expression for the last part of the net name, instead of `nets` |
| `pairs` | `{name: [P net, N net]}`, driven in opposite directions |
| `quiet` | list of nets that are in the model but never driven, such as a reference voltage. Their crosstalk is recorded in every run |
| `scenarios` | `{name: {drive: PART, loads: {PART: {ohm: ..., pf: ...}}, net_loads: {...}}}` |

`loads` needs every part on these nets, except resistors whose other side is an AC ground. `ohm` is the driver's output
resistance or the receiver's termination (use something like 10000 for an unterminated input), `pf` the capacitance
across it. A decoupling capacitor on a quiet net is a load of a few hundredths of an ohm: the way through its two pads is modelled.

`net_loads` is for parts that look different on some nets, such as a DRAM that terminates DQ but not the address. The first regular
expression that matches the last part of the net name and has the part counts; for all others, `loads` does:

```yaml
loads: {U1: {ohm: 40}, U2: {ohm: 10000, pf: 1.3}}
net_loads:
  DQ\d+: {U2: {ohm: 60, pf: 1.5}}
```

## mesh

| Key | Default | Meaning |
|---|---|---|
| `xy_mm` | 0.04 | cell size along the board. A third of the narrowest trace or less; `kicad-openems plan` suggests one that fits |
| `dielectric_cells` | 3 | cells through each dielectric |
| `margin_mm` | 1.0 | board around the nets that is included. Beyond it, the model acts as if the board went on. Crosstalk through the planes comes out a little too high near the edge; 3 mm is within 15 % |
| `air_mm` | 0.4 | air above and below |
| `via_clearance_mm` | 0.1 | gap between signal vias and planes. At least 1.5 cells |
| `package_mm` | 0.15 | height of a part's ground sheet above its pads |

Halving `xy_mm` means four times the cells, and somewhat more timesteps.

## pulse

| Key | Default | Meaning |
|---|---|---|
| `fmax_ghz` | 5 | highest frequency of the pulse |
| `time_ns` | 2.5 | simulated time for each driver. The pulse takes about 1.2 ns at 5 GHz, and the board has to settle after it: a run with more than 0.1 % left at the end is rejected |
| `max_ns` | | go on after `time_ns` until less than 0.1 % is left, and reject the run only if it still rings after `max_ns`. Every driver then gets a simulation of its own, so nothing can be left of the one before. That costs one operator build per driver. Not with `fields` |

Changing anything here makes finished runs outdated: see [up_to_date.md](up_to_date.md).

## neighbours

When a signal outside a group is reported for being close to it. See [up_to_date.md](up_to_date.md#signals-next-to-a-group).

| Key | Default | Meaning |
|---|---|---|
| `gap_mm` | 0.5 | copper to copper. A few times the distance to the plane is far enough: coupling falls off quickly |
| `length_mm` | 1.0 | shorter stretches than this, all together, are not reported |
| `ignore` | none | regular expression for the last part of the names of nets that do not matter |

These change no results, so finished runs stay up to date.

## archive

| Key | Default | Meaning |
|---|---|---|
| `dir` | none | zip every finished run and move it here. `--archive DIR` does the same |
| `remove_local` | false | delete the raw files afterwards; `run.json` stays so that the run counts as done |

## real_planes

With `real_planes: true`, the model has the copper of all AC-ground nets as it is on the board: filled zones on every
layer, tracks and pads. Capacitors between two of these nets are taken as a short, which they are at these frequencies.

- `planes` still has to name the plane layers. Each needs a filled AC-ground zone in the region, or it is an error.
- Supply planes count only if their net matches `ac_ground`. Otherwise their copper is left out, with a warning.
- Gaps narrower than two mesh cells may close up. Set `mesh.xy_mm` to half of the narrowest split or less.
- Parts are grounded only through their own pads, tracks and vias, so those have to be routed.

## fields

With `fields: true` (and `pip install h5py`), every run also gets `fields.npz`: the vertical electric field halfway
between a signal layer and its nearest plane. `numpy.load` reads it.

| Key | Holds |
|---|---|
| `F.Cu`, `B.Cu`, ... | the field as 8-bit integers from -127 to 127, `[time, y, x]`. The first row is at the smallest y |
| `F.Cu.scale`, ... | V/m per step. The strongest field of the layer is 127 steps |
| `F.Cu.time_ps`, ... | time of each frame, about 12 ps apart at 5 GHz |
| `F.Cu.z_mm`, ... | height of the recorded plane in the model, where the top copper is at 0 and copper has no thickness |
| `x_mm`, `y_mm` | the outer edges of the frames, in KiCad's coordinates |

The field points from the layer to its plane, so the sign is flipped for layers whose plane is above them.

This is for looking at, not for measuring: use the port voltages of a run without it for numbers. Runs with `fields` are kept even if they
still ring at the end.

`--field-cells N`, or `field_cells: N` in the config, averages N x N mesh cells into one, for smaller files. Neither this
nor the 8 bits touch the simulation itself. To change it later, the run has to be repeated.

Runs are then written when their batch has ended, not one by one. Use `batch: 1` for long jobs that may be interrupted.

## stackup

```yaml
stackup:
  - {name: F.Cu, copper: true, thickness: 0.035}
  - {name: prepreg, copper: false, thickness: 0.11, er: 4.3, loss_tangent: 0.02}
  - {name: In1.Cu, copper: true, thickness: 0.035}
  # ...
```
