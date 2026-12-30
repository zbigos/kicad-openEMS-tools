# The files of a run

Every driver of every scenario has a folder `work/runs/<group>/<scenario>/<driver>/`. In an archive, the same files are in
`<group>__<scenario>__<driver>.zip`.

| File | Holds |
|---|---|
| `run.json` | what was simulated, below. It is written last, so a folder that has it is complete |
| `port_ut_<n>` | time (s) and voltage (V) at port n, two columns |
| `port_it_<n>` | time (s) and current (A) at port n, from the part into the pad |
| `fields.npz` | the field over time, with `fields: true`: see [config.md](config.md#fields) |

## run.json

| Key | Holds |
|---|---|
| `format` | 1. It goes up when a key changes its meaning or is removed |
| `board` | name of the board file |
| `board_sha256` | checksum of the board file that was simulated |
| `also_boards` | checksums of later versions of the board that this run holds for too. Missing if there are none |
| `not_simulated` | signals that run close to the group but are not in it, so their crosstalk is missing. One entry for each, below. On the board of the last `check` or `run` |
| `model_sha256` | checksum of what openEMS was given. See [up_to_date.md](up_to_date.md) |
| `fmax_ghz` | the pulse holds little energy above this, so neither do the results |
| `group` | from the config |
| `scenario` | from the config |
| `driver` | the net or pair that was driven |
| `time_ns` | simulated time |
| `quiet` | nets that no run of the group drives, because the config says so. Missing in runs from before 30 December 2026 |
| `ports` | one entry for each pad of the group's nets |

A port has:

| Field | Holds |
|---|---|
| number, name | the number in the file names, and `net.part.pad` |
| net, ref, pad, layer, x, y | where it is. mm, in KiCad's coordinates |
| ohm, pf | its load. For the driving port, ohm is the resistance of the driver |
| excite | 1 for the driving port, -1 for the other half of a pair, 0 for all others |

To tell whether a run belongs to a board file, look for the checksum of the file in `board_sha256` and in `also_boards`. Runs
from before 23 December 2026 have neither `model_sha256` nor `also_boards`; older ones not even `board_sha256`.

An entry of `not_simulated` has `net`, the net of the group it is `next_to`, `layer`, `gap_mm` (the smallest) and `length_mm`.

## Getting a transfer function

The voltages are those of a short pulse, on no particular scale. What means something is their ratio to the source behind the
driving resistor:

```
source = voltage + ohm * current        at the driving port
H(f)   = spectrum(voltage at a port) / spectrum(source)        up to fmax_ghz
```

`kicad_openems.results.load(folder)` returns the voltages and the source. The model is linear, so any edge or bit pattern
follows from H, and the effects of several drivers add up.
