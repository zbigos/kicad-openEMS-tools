# Blender demo

The board of [three_traces](../three_traces) as a KiCad project with its ground planes filled, and the field under the
traces over time. It is the smallest set of files for building an animation: copper from the STEP file, light from the
fields.

| | |
|---|---|
| `blender_demo.kicad_pro`, `.kicad_pcb` | the board. It has no schematic and no 3D models of the parts |
| `config.yaml` | what was simulated: U1 drives A, B and C in turn |
| `results/<net>.npz` | the field while that net is driven: about 200 frames each for F.Cu and B.Cu |

The STEP file with copper, pads, vias, planes and solder mask comes from KiCad 9 or newer:

```bash
kicad-cli pcb export step --subst-models --include-tracks --include-pads --include-zones \
    --include-inner-copper --include-soldermask -o blender_demo.step blender_demo.kicad_pcb
```

## Reading the fields

```python
import numpy as np
data = np.load("results/A.npz")
data["F.Cu"]                   # -127 to 127, [time, y, x], 201 x 101 x 181
data["F.Cu.scale"]             # V/m per step, if you need it
data["F.Cu.time_ps"]           # when each frame was
```

[docs/config.md](../../docs/config.md#fields) lists the rest. If you want an image sequence, make it on the spot:

```python
import cv2
for k, frame in enumerate(data["F.Cu"]):
    cv2.imwrite(f"/tmp/frame_{k:04d}.png", (frame.astype(int) + 128).astype(np.uint8))     # mid-grey: no field
```

## Placing them on the board

In mm, in the coordinates of that STEP file: x as in KiCad, y negated, z = 0 at the bottom of the board body.

| | x | y | z |
|---|---|---|---|
| Board outline | 18 to 29 | -24.2 to -17.8 | 0 to 0.69 |
| F.Cu frames | 18.975 to 28.025 | -24.025 to -18.975 | 0.635 |
| B.Cu frames | the same | the same | 0.055 |

- The first row is at the top of the board, as in an image file, so a sequence like the one above fits a plane of that
  size with ordinary UVs. Load it as **Non-Color**.
- Blender's own pixel arrays start at the bottom. Flip the rows (`frame[::-1]`) if you fill one directly.
- The sign on B.Cu is flipped, because its plane is above it and not below.
- Most of each trace is well below the strongest field, so expect to turn the gain up: 3 is a good start.
- Every layer of every file has its own scale. For true relative brightness, multiply by `<layer>.scale`. Do that for
  B.Cu of A and B at least: there is almost nothing there, but on its own scale it looks as bright as the rest.
- The frames are 12.4 ps apart. The pulse is visible from about frame 24 to 82, and the rest is dark.
- C goes down to B.Cu between its two vias, so its run needs both layers. For A and B, F.Cu is enough.

To redo the simulation, run `kicad-openems run config.yaml`: about two minutes on two cores. New runs land in `work/`,
with the voltages at the pads as well.
