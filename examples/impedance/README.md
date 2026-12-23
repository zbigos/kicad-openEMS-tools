# Impedance check

Known answers to test the simulation against. All traces are 0.2 mm from their planes.

| Name | What | Reference |
|---|---|---|
| `LINE` | one trace on the top layer | Hammerstad and Jensen 1980 |
| `DEEP` | one trace on In2, between two planes, reached by blind vias | Wheeler 1978 |
| `P`, `N` | two traces side by side on the top layer | Kirschning and Jansen 1984 |

```bash
kicad-openems run config.yaml && python check.py      # about four minutes on two cores
```

`check.py` compares the impedance, and how much the board slows the signal down (`er_eff`). A pair has two of each: one
with both traces driven alike (even) and one with them driven oppositely (odd). Their difference is the crosstalk. The
test suite allows 5 % on impedance, 3 % on `er_eff` and 10 % on coupling.

Every trace is there twice, 15 and 30 mm long. Pads, vias and packages at the ends add something of their own, and
comparing the two lengths takes that out.
