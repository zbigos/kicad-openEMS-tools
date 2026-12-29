# kicad-openEMS-tools

Simulate nets of a KiCad board in [openEMS](https://www.openems.de), straight from the `.kicad_pcb` file.

You name the nets, say what drives them and what they end in, and get a time-domain field simulation for each one: the
voltage and current at every pad, on the driven net and on its neighbours. There is no Gerber export and no model to
draw by hand.

![The example board, a driven trace, and what its neighbours pick up](docs/img/three_traces.png)

**On this page:** [quick start](#quick-start) · [your own board](#your-own-board) · [results](#results) ·
[long jobs](#long-jobs) · [why it is fast](#why-it-is-fast) · [accuracy](#accuracy) ·
[what is simulated](#what-is-simulated) · [split planes](#split-planes) · [limits](#limits)

## Quick start

openEMS is built from source. On Ubuntu, Debian or WSL:

```bash
sudo apt install build-essential cmake git libhdf5-dev libvtk9-dev libboost-all-dev libcgal-dev \
    libtinyxml-dev qtbase5-dev libvtk9-qt-dev cython3 python3-pip python3-venv
git clone https://github.com/zbigos/kicad-openEMS-tools && cd kicad-openEMS-tools
tools/install_openems.sh                       # into ~/opt/openEMS, about 4 minutes on two cores
source ~/opt/openEMS/venv/bin/activate
```

If you already have openEMS 0.37 with its Python module, `pip install -e .` in that Python is enough.

Then run the example, three traces on a four-layer board. It takes about a minute
and a half on two cores:

```console
$ kicad-openems run examples/three_traces/config.yaml
0 runs done, 6 to go in 2 batch(es)
start  traces/forward [A, B, C]
build  traces/forward [A, B, C]: 1 s
done   traces/forward/A, 10 s left in this batch
...
$ kicad-openems show examples/three_traces/config.yaml
traces/forward/A: should settle at 0.6000
  A.U1.1                   settles at +0.5985, peak 0.4417
  A.U2.1                   settles at +0.5985, peak 0.5158
  B.U1.2                   settles at +0.0000, peak 0.0511
...
```

`pytest` runs the tests, and `pytest -m "not solver"` only the quick ones.

## Your own board

```yaml
board: my_board.kicad_pcb
planes: [In1.Cu, In3.Cu]               # copper layers that are solid ground
ac_ground: 'GND|\+.*|.*VTT.*'          # nets that are ground for AC: ground and decoupled supplies
mesh: {xy_mm: 0.04}                    # a third of the narrowest trace, or less; `plan` suggests a value

groups:
  byte0:
    nets_regex: 'DQ[0-7]|DM0'          # or nets: [DQ0, DQ1, ...]
    pairs: {DQS0: [DQS0_P, DQS0_N]}    # driven as +1 and -1
    scenarios:
      write:
        drive: U1
        loads:
          U1: {ohm: 40}                # the driver's output resistance
          U2: {ohm: 60, pf: 1.5}       # the receiver: termination and input capacitance
      read:
        drive: U2
        loads:
          U1: {ohm: 50, pf: 5}
          U2: {ohm: 34}
```

Nets that affect each other go in one group. In every scenario each net is driven once while the others listen, so the
file above gives 10 write runs and 10 read runs. Resistors to an AC ground need no entry: their value is read from the
board. The stackup comes from the board too (Board Setup > Physical Stackup), unless the config has its own. For
animations, `fields: true` also saves the field over time, as in [examples/blender_demo](examples/blender_demo). Every
key is in [docs/config.md](docs/config.md).

Look before you run:

```bash
kicad-openems plan my.yaml --speed 200         # runs, loads on every pad, size, time at 200 Mcells/s, warnings
```

## Results

Each run gets a folder, `work/runs/<group>/<scenario>/<driver>/`:

| File | Holds |
|---|---|
| `run.json` | the ports: net, part, pad, position, load, and which one was driven. Written last, so it marks a finished run |
| `port_ut_<n>`, `port_it_<n>` | voltage and current of port `n` against time, in openEMS's own text format |

From Python, `kicad_openems.results.load(folder)` reads a run and gives the settled and peak voltage of any pad.

After each run the settled voltage is compared with the plain resistor divider. A net that is shorted or broken in the
model shows up as a `CHECK` line instead of as a strange result later.

[docs/output.md](docs/output.md) describes the files of a run, for reports and scripts of your own.

## Long jobs

- **Stopping and resuming:** Ctrl-C keeps every finished run. The same command carries on with the rest.
- **Getting results off the machine:** `--archive DIR` zips every run as soon as it is finished and moves it to `DIR`,
  such as a mounted network drive. If `DIR` can't be reached, the simulations go on and `kicad-openems archive` sends
  the rest later. With `archive: {dir: ..., remove_local: true}` in the config, the raw files are then deleted.
- **More at once:** `-j 2 -t 8` runs two batches with eight threads each.
- **On several machines:** `--only byte0/write/DQ0 byte0/write/DQ1` runs just these nets. The rest of the group stays in the
  model, so the crosstalk is the same as when everything runs on one machine. Copy the `work/runs` folders of all machines
  together, and `show`, `check` and reports see one finished simulation.
- **In a container or on a rented pod:** always set the threads with `-t`, and `JOBS` for `tools/install_openems.sh`. Many
  containers show all cores of the host, not the few that you rent.

## After changing the board

Run the same command again. It keeps every run that still holds, and only repeats the groups whose model has changed:

```console
$ kicad-openems check my.yaml                  # takes seconds, needs no openEMS
byte0/write
  10 up to date: DQ0, DQ1, DQ2, DQ3, DQ4, DQ5, DQ6, DQ7, DM0, DQS0
byte1/write
  10 OUTDATED, the model has changed: DQ8, DQ9, ...
$ kicad-openems run my.yaml                    # repeats byte1/write only
```

Both also warn about other signals that run close to a group without being simulated, such as an address trace that was moved next
to DQ3. Its crosstalk is in no result, old or new, so `check` does not pass until it is added to the group or marked as harmless.

What counts is what the solver would be given, not the board file: moving a via of byte 1 does not touch byte 0. Old runs are
moved to `work/outdated`, not deleted. [docs/up_to_date.md](docs/up_to_date.md) says what counts as a change and what does not.

## Why it is fast

Before its first timestep, openEMS works out the material at every mesh edge. For a routed board that used to take
longer than the simulation itself. Two things help:

1. **Copper as boxes.** openEMS checks every polygon against every edge of the mesh, wherever it is, but skips boxes that
   are nowhere near. So tracks, pads and zones are snapped to the mesh here and handed over as boxes.
2. **Shared builds.** All drivers of a scenario use one build. They are excited one after the other in a single
   simulation, and the recording is cut into one run per driver. `--batch N` limits how many share a build.

| One byte lane of a DDR3 board, 3.6 Mcells, 2 cores | Setup | For 10 runs |
|---|---|---|
| Polygons, one build per run | 523 s | 87 min |
| Boxes | 25 s | 4 min |
| Boxes and a shared build | 25 s | 25 s |

The solving itself takes as long as before.

## Accuracy

[examples/impedance](examples/impedance) simulates plain traces on the top layer, between two planes and side by side,
and compares them with the textbook:

```console
$ kicad-openems run examples/impedance/config.yaml && python examples/impedance/check.py
              impedance (ohm)           er_eff
              simulated  textbook       simulated  textbook
top layer          49.4      49.9   -1 %     3.23      3.27   -1 %
inner layer        45.9      44.1   +4 %     4.30      4.30   +0 %
pair, even         55.1      56.2   -2 %     3.43      3.50   -2 %
pair, odd          43.0      42.9   +0 %     2.96      2.96   -0 %
coupling of the pair: 6.2 %, textbook 6.7 %
```

The mesh decides how close you get. A trace can only be a whole number of cells wide, so with 5 to 8 cells of arbitrary
size the impedance was off by up to 6 %. `kicad-openems plan` says how many cells your tracks are, and which `xy_mm`
makes it a whole number.

Coupling reads low between narrow traces of thick copper, because copper has no side walls in the model. For 0.09 mm
traces of 35 µm copper, 0.1 mm apart and 0.071 mm above their plane, a 2D calculation puts near-end coupling about 15 %
and far-end crosstalk about 25 % too low.

## What is simulated

| | |
|---|---|
| Copper | tracks, arcs and pads of the group's nets, without loss. It has no thickness in the model, and is made slightly wider to make up for that |
| Dielectrics | from the stackup, with loss |
| Planes | solid sheets over the whole region, with a clearance around every signal via; or the board's own copper, below |
| Vias | between the layers they join on the board, blind and buried ones too. AC-ground vias tie the planes together |
| Parts | a ground sheet just above the pads, tied to the nearest plane at the part's ground pads |
| Loads | a resistor, with a capacitor across it, from each pad to its part's ground sheet |
| Source | a Gaussian pulse from DC to `fmax_ghz`, behind the driver's resistance |

## Split planes

By default the plane layers are solid, which is quick and right for most boards. When a trace crosses a split, `plan`
and `run` warn about it. Then add this to the config:

```yaml
real_planes: true
```

Now the filled zones of the board are used, with their splits, slots and islands, along with the ground copper on the
other layers. Capacitors between two AC-ground nets (`C1`, `C2`, ...) join them, as they do on the board. Fill all zones
in KiCad (B) and save before you run it.

In the example board, a 0.6 mm split under A and B raises the far-end crosstalk between them by about 80 %.

## Limits

- Rounded pads are treated as rectangles, and through-hole pads as pads on the top layer only.
- Backdrilled vias keep their full length.
- Nets outside the group are not in the model.
- There are no package models, only the loads you give.
- Tested with openEMS 0.37 on Linux.

[AGENTS.md](AGENTS.md) is a guide for AI agents, and for anyone working on the code.
