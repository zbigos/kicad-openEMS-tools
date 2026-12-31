# Agent guide

This repo turns nets of a KiCad board into openEMS simulations and runs them. It stops at the raw port voltages and
currents: reports and plots belong elsewhere.

## Setting up a simulation

1. **Collect the facts.** Which nets, which part drives, and for every part on them its output resistance, termination
   and input capacitance. Take them from data sheets or the user; never make them up. Also which layers are solid
   ground, and the stackup if the board file has none.
2. **Write the config** (`docs/config.md`). Put nets that couple to each other in one group.
3. **Run `kicad-openems plan`** and read all of it. Check that every pad has the load you expect and exactly one part
   drives. Take the `xy_mm` it suggests, unless that makes the job too long. Fix every `WARNING`: they mean wrong results, not slow ones.
4. **Estimate the time** with `--speed`. If you don't know the machine's speed, start the run and read `Speed:` in
   `work/batches/*/solver.log`. Tell the user before starting anything longer than a few minutes.
5. **Start with one scenario**, using `--only group/scenario`. Look at `kicad-openems show`: the driven net must settle
   where it should, and the quiet nets near 0.
6. **Then run the rest.** On a rented or temporary machine, always use `--archive` with a directory that outlives it.
   To use several machines, give each some nets with `--only group/scenario/net`, and copy their `work/runs` together. Give all
   of them the same board and config files. Never split a group in the config for this: that would leave out crosstalk.

## Reading what it says

| Message | Meaning |
|---|---|
| `CHECK ... settles at` | the driven net is shorted or broken in the model. Do not use the run: check the mesh, layers and `ac_ground` |
| `WARNING ... crosses` | a trace crosses a split plane, and the model has it solid. Set `real_planes: true` |
| `CHECK ... left out the ground sheet` | openEMS dropped a plane. Do not use the runs; this is a bug in the model |
| `CHECK ... still ringing` | more than 0.1 % of the pulse is left at the end. Set `pulse.max_ns`, or raise `pulse.time_ns`, but first ask why it rings |
| `REJECTED` | the run failed a check above. It is in `work/rejected`, not a result, and the rest of its batch was stopped: what rings is still there when the next driver starts. Never copy it to `runs` |
| `FAILED` | the solver stopped. The reason is at the end of the log it names |
| `WARNING ... is not simulated` | another signal runs close to the group, and its crosstalk is missing. Add it to the group. Use `neighbours.ignore` only if the user says that it does not matter |
| `OUTDATED` | the model has changed since the run. `run` repeats it |
| `the board or the config has changed since this was started` | someone saved the board or the config during a long job. Run the same command again |
| `archive failed` | results are still in `work/runs`. Fix the directory, then run `kicad-openems archive` |
| `Unused primitive (type: Polygon)` in a log | a few are normal: small copper pieces between mesh lines. Many mean missing copper |

Exit codes: 0 fine, 1 a simulation or the archive failed, 2 bad config, board or installation.

## After a change to the board or the config

1. Run `kicad-openems check`. It says which finished runs still hold, and notes in those that they are good for the new board
   too, so that reports accept them. Do this even if you think that nothing relevant has changed.
2. If runs are `OUTDATED`, tell the user which groups and how long they will take, then use `run`. It repeats only those, and
   moves the old ones to `work/outdated`. If the change was a mistake, undo it instead: then they are up to date again.
3. Runs `without a checksum of the model` are from an older version of this program. Nobody can tell whether they hold. Ask
   before deleting them, if they took long to make.

Never write `model_sha256` or `also_boards` by hand to avoid a simulation.

## The code

In `kicad_openems/`, in the order the work flows:

| File | Holds |
|---|---|
| `cli.py`, `config.py` | the commands, and the YAML file checked into dataclasses |
| `board/` | `reader.py` and `sexpr.py` read `.kicad_pcb` files, `stackup.py` has the heights of the copper layers |
| `model/` | `nets.py` goes from a group to its drivers, ports and loads, `geometry.py` makes the region, mesh and copper outlines, `copper.py` draws tracks, pads and zones, `planes.py` handles the board's real planes, `build.py` makes the openEMS model, `fingerprint.py` the checksum of it |
| `simulate/` | `jobs.py` says what to run, where it goes, and cuts a batch into runs. `schedule.py` supervises, `solve.py` is the process that solves, `archive.py` makes the zips, `upkeep.py` finds runs that no longer match the board |
| `results/` | `ports.py` reads runs back, `fields.py` cuts field recordings into one file per run |

- Only `build()` in `model/build.py` and `solve.py` import openEMS, so everything else works and can be tested without it.
- openEMS runs in a process of its own because it changes directory and can take the interpreter down with it.
- A shared build relies on the model being linear and at rest when the next driver starts. Keep the check on what is
  left at the end of a run.
- Flat copper goes to openEMS as boxes from `boxes()` in `model/geometry.py`, never as polygons: those are slow to set up
  and leave loose stubs along traces, which made signals 4 % too slow.
- The model ends in its own wave impedance (`_add_rim`), because the board goes on there. Metal walls made it ring for many ns, and hid
  crosstalk that goes through the planes. `tests/test_edges.py` has both, and that it hardly matters where the board is cut.
- After touching the model, check `examples/impedance` against the textbook. A test does this too.
- Heights of flat copper have to go through `level()` in `board/stackup.py`. openEMS silently drops a sheet or trace that
  is off its mesh line by the last digit of a float, and the settled voltages do not always show it.
- Everything that openEMS is told goes through `assemble()` in `model/build.py`, on the objects it is given. The checksum of the
  model is taken there, so a setting that takes another way would go unnoticed. The other side of this: any change to what
  `assemble()` does makes all finished runs of every user outdated. Do that for better results, not for tidiness.
- `run.json` marks a finished run, so it has to be written last. Other tools read it: adding a key is fine; if one changes
  its meaning or goes, raise `format` and change `docs/output.md`.
- No Python file over 350 lines; aim for 250. `mypy kicad_openems` has to pass.
- `pytest -m "not solver"` takes seconds. Run the full `pytest` after touching `model/build.py` or
  anything in `simulate/`.
- After changing the example, run it again and redraw the picture with `tools/draw_example.py`.
