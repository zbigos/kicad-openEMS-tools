# Impedance check

A known answer to test the simulation against: a 0.36 mm trace, 0.2 mm above a ground plane.

```bash
kicad-openems run config.yaml && python check.py      # about a minute on two cores
```

`check.py` compares the impedance, and how much the board slows the signal down, with the textbook (Hammerstad and
Jensen, with the thickness of the copper). They should agree to within about 2 %. The test suite allows 3 %.

The board has two such traces, 15 and 30 mm long. The pads and packages at the ends add something of their own, and
comparing the two lengths takes that out.
