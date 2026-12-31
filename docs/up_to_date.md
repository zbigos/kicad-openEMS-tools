# Which runs still hold

A simulation takes minutes to hours, and boards change all the time. So every finished run remembers what exactly was simulated,
and after a change only the runs that are really affected are repeated.

```bash
kicad-openems check my.yaml          # tell which runs still hold. Seconds, no openEMS needed
kicad-openems run my.yaml            # the same, then simulate what does not hold or is missing
```

## How it works

A checksum of the board file is not enough: it changes with every silkscreen text. A checksum of selected board data is risky:
forget one input, and an outdated run passes for a good one.

Instead, the checksum is taken of the model. The program builds the model as usual, but in place of openEMS there is an object
that only writes down every call: each mesh line, copper box, via, clearance, dielectric, ground sheet, load, and the pulse. These
lines are sorted and hashed. If two models have the same checksum, openEMS would be given the same thing, so the results are the
same too.

It is taken for a group in a scenario, such as `byte0/write`, since its drivers share the model. It ends up in `run.json` as
`model_sha256`.

| State | Meaning | `check` | `run` |
|---|---|---|---|
| up to date | same model | notes the new board file in the run | the same |
| outdated | another model | says so | moves the run to `work/outdated` and simulates again |
| without a checksum | made before 23 December 2026 | says so | says so and leaves it alone |
| not done | | says so | simulates it |

`check` exits with 0 if everything is up to date, 1 if not, and 2 if the config or the board is bad.

## What counts

| Change | Outdated? |
|---|---|
| Copper, vias or pads of the group's nets | yes |
| Stackup: thickness, dielectric constant, loss | yes |
| Loads, termination, driver | yes |
| `mesh`, `pulse`, `planes`, `ac_ground` where it touches the region, `real_planes` | yes |
| Ground vias in the region, ground pads of the parts involved | yes |
| Filled ground zones in the region, with `real_planes: true` | yes |
| A net added to the group or taken out of it, or renamed | yes, for the whole group |
| An update of this program that builds the model differently | yes, for everything |
| Copper of any other net | no: it is not in the model. But see [signals next to a group](#signals-next-to-a-group) |
| Anything outside the region: other bytes, other parts, silkscreen, the outline | no |
| The order of things in the board file | no |
| `batch`, `archive`, `work_dir`, `fields`, `field_cells` | no |

`fields: true` alone repeats nothing, since voltages stay the same. To get the field of a finished run, delete its folder.

The version of openEMS is not part of the checksum. After updating it, delete `work/runs` if you want everything from the new one.

## Signals next to a group

Only the nets of a group are in its model. If an address trace moves right next to DQ3, simulating the byte again gives the very same
numbers, so its runs are not outdated. They are incomplete: the crosstalk from that trace was never in them.

So `plan`, `run` and `check` look at the board as it is now, for tracks of other nets close to the group:

```
WARNING: CKE runs 6.0 mm next to DQ5 on F.Cu, 0.15 mm away, and is not simulated. Add it to the group, or to neighbours.ignore if it does not matter
```

With such a warning, `check` exits with 1 even if every run is up to date. The nets also end up in `run.json` as `not_simulated`, so
that a report can show them. There are two ways to deal with one:

- **Add it to the group.** That changes the model, so the group is simulated again, now with this net.
- **Decide that it does not matter**, for example because it never switches while the group does, and list it:

  ```yaml
  neighbours: {ignore: 'VREF|RESET_N'}
  ```

A net is reported if it is closer than `gap_mm` (0.5) for more than `length_mm` (1.0), added up over the board: see
[config.md](config.md#neighbours). It counts on the same layer, and on another one if there is no plane in between. AC ground does not
count. Only tracks are looked at, not vias, pads or zones, and only layers that are in the stackup of the config.

## Runs and board files

Reports have to know whether a run belongs to the board in front of them, without building models. For that, `run.json` lists
board files by checksum: `board_sha256` is the one that was simulated, and `also_boards` has every later one for which `check` or
`run` found the same model. So after a change to the board, run `check` before making a report. The copy of `run.json` in an
archived zip is changed as well. If the archive can't be reached, `check` says `archive failed` and exits with 1; run it again later.

## Changing your mind

Outdated runs are moved, not deleted: `work/outdated/<group>/<scenario>/<driver>.<start of its checksum>/`. If you go back to the old
layout, move the folder back to `work/runs/<group>/<scenario>/<driver>/`, and `check` will find it up to date. An archive has only one
zip for each run, so the new result replaces the old one there.

Delete `work/outdated` whenever you like.

## Changing the board during a long job

The model is built once more when each batch starts. If it is no longer what the job started with, because somebody saved the
board in KiCad meanwhile, the batch stops with `the board or the config has changed since this was started`. Runs that are finished
by then stay. Start the same command again to go on with the new board.
