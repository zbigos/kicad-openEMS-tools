"""openEMS against the line equations: whole waveforms at every pad, with the loads of a DDR3 bus. About eight minutes on two cores.

The first tests check the reference itself against numbers worked out by hand. They need no openEMS.
"""
import shutil

import numpy as np
import pytest
import yaml

from helpers import ROOT
from kicad_openems import results
from kicad_openems.cli import main
from reference import LIGHT, step_of_run, waveforms

IMPEDANCE = ROOT / "examples/impedance"
LOSS = 2 * np.pi * 1e9 * 0.02                                # of the laminate in the model: conductivity over permittivity


def at(time, values, ps):
    return float(np.interp(ps * 1e-12, time, values))


def test_reference_matched_line():
    time, v = waveforms([(50, 3.24)], 30, [(50, 0)], [(50, 0)], 100)
    assert v[1, 0][-1] == pytest.approx(0.5, abs=1e-3)
    assert np.interp(0.25, v[1, 0][:200], time[:200]) * 1e12 == pytest.approx(180.1 + 84.7, abs=1)         # 30 mm / (c / 1.8), half an edge


def test_reference_bounces_like_the_diagram():
    """25 ohm into 50 ohm, open at the end: 4/3 arrives, and every round trip brings -1/3 of the last."""
    time, v = waveforms([(50, 3.24)], 30, [(25, 0)], [(1e9, 0)], 50)
    level, step = 0.0, 4 / 3
    for trip in range(4):
        level, step = level + step, -step / 3
        assert at(time, v[1, 0], 180.1 * (2 * trip + 1) + 130) == pytest.approx(level, abs=2e-3)


def test_reference_charges_a_capacitor():
    """50 ohm and 2 pF, no line: 1 - 1/e after 100 ps, counted from the middle of the edge."""
    time, v = waveforms([(50, 1.0)], 0.001, [(50, 0)], [(1e9, 2e-12)], 20)
    assert at(time, v[1, 0], 100 + 17) == pytest.approx(1 - np.exp(-1), abs=0.01)


def test_reference_crosstalk():
    """Matched: near end (even - odd) / (even + odd) / 4 as long as the line, far end half of the difference of two late edges."""
    even, odd = (56.2, 3.5), (42.9, 2.96)
    _, v = waveforms([even, odd], 30, [(50, 0)] * 2, [(50, 0)] * 2, 100)
    assert v[0, 1].max() == pytest.approx((56.2 - 42.9) / (56.2 + 42.9) / 4, rel=0.02)
    apart = 30 * (np.sqrt(3.5) - np.sqrt(2.96)) / LIGHT * 1e12
    assert v[1, 1].min() == pytest.approx(-0.25 * np.sin(np.pi * apart / (2 * 100 / 0.59)), rel=0.03)


def test_reference_loses_energy():
    """A quarter wave between a short and an open end rings at c / (4 L sqrt(er)) and dies as exp(-loss t / 2)."""
    time, v = waveforms([(50, 4.0)], 20, [(0.05, 0)], [(1e9, 0)], 60, loss=1e9, end=8e-9)
    ringing = v[1, 0] - 1
    peaks = [np.abs(ringing[(time > a * 1e-9) & (time < (a + 0.6) * 1e-9)]).max() for a in (2, 6)]
    assert peaks[1] / peaks[0] == pytest.approx(np.exp(-1e9 / 2 * 4e-9), rel=0.06)


CASES = {   # name: (group, driver, length, loads near, loads far, edge in ps, simulated ns): ohm and pF
    "matched": ("line15", "LINE15", 15, (50, 0), (50, 0), 180, 2.5),
    "data write": ("line30", "LINE30", 30, (40, 0), (60, 1.5), 180, 2.5),
    "strong driver, open end": ("line15", "LINE15", 15, (17, 0), (10000, 1.3), 180, 6),
    "address with the FPGA's capacitance": ("line30", "LINE30", 30, (40, 7.65), (39, 1.3), 180, 4),
    "short driver, long wave": ("line30", "LINE30", 30, (100, 0), (10000, 0), 180, 6),
    "crosstalk, matched": ("pair15", "P15", 15, (50, 0), (50, 0), 180, 2.5),
    "crosstalk, matched, longer": ("pair30", "P30", 30, (50, 0), (50, 0), 180, 2.5),
    "crosstalk, data write": ("pair30", "P30", 30, (40, 0), (60, 1.5), 180, 3),
    "crosstalk, open ends": ("pair15", "P15", 15, (25, 0), (10000, 1.3), 180, 8),
}


@pytest.fixture
def simulate(tmp_path):
    pytest.importorskip("openEMS")

    def go(group, driver, near, far, time_ns, **more):
        config = yaml.safe_load((IMPEDANCE / "config.yaml").read_text())
        only = config["groups"][group]
        scenario = only["scenarios"]["forward"]
        first, second = scenario["loads"]
        scenario["loads"] = {first: dict(zip(("ohm", "pf"), near)), second: dict(zip(("ohm", "pf"), far))}
        only.update(more.get("group", {}))
        scenario.update(more.get("scenario", {}))
        config.update(groups={group: only}, pulse=dict(fmax_ghz=5, time_ns=time_ns, **more.get("pulse", {})))
        shutil.copy(IMPEDANCE / "board.kicad_pcb", tmp_path)
        (tmp_path / "config.yaml").write_text(yaml.safe_dump(config))
        code = main(["run", str(tmp_path / "config.yaml"), "--only", f"{group}/forward/{driver}"])
        place = "runs" if code == 0 else "rejected"
        return code, results.load(tmp_path / "work" / place / group / "forward" / driver)
    return go


def modes_of(group, monkeypatch):
    monkeypatch.syspath_prepend(IMPEDANCE)
    textbook = pytest.importorskip("textbook")
    return list(textbook.microstrip_pair(0.36, 0.2085, 0.2, 0.035, 4.3)) if group.startswith("pair") else [textbook.microstrip(0.36, 0.2, 0.035, 4.3)]


@pytest.mark.solver
@pytest.mark.parametrize("case", CASES)
def test_waveforms_match_the_line_equations(case, simulate, monkeypatch):
    group, driver, length, near, far, edge, time_ns = CASES[case]
    code, run = simulate(group, driver, near, far, time_ns)
    assert code == 0
    modes = modes_of(group, monkeypatch)
    count = len(modes)
    si = [(ohm, pf * 1e-12) for ohm, pf in (near, far)]
    time, book = waveforms(modes, length, [si[0]] * count, [si[1]] * count, edge, LOSS, time_ns * 1e-9)
    seen_at, seen = step_of_run(run, edge)
    nets = [driver] + [net for net in dict.fromkeys(port["net"] for port in run.info["ports"]) if net != driver]
    parts = list(dict.fromkeys(port["ref"] for port in sorted(run.info["ports"], key=lambda port: -port["excite"])))
    swing = max(np.abs(book[side, 0]).max() for side in (0, 1))
    worst = {}
    for port in run.info["ports"]:
        key = parts.index(port["ref"]), nets.index(port["net"])
        worst[port["name"]] = float(np.abs(np.interp(time, seen_at, seen[port["name"]]) - book[key])[time < seen_at[-1] * 0.98].max())
        print(f"{case}: {port['name']} peak {np.abs(book[key]).max():.4f} by the book, {np.abs(seen[port['name']]).max():.4f} simulated, "
              f"largest difference {worst[port['name']]:.4f}")
    # At any moment, not only of the peak. 5 % of the swing is a delay of 7 ps on an edge of 180 ps. On the neighbour the book lacks the pads and
    # packages at both ends, which couple 0.8 % of the source, whether the traces are 15 or 30 mm long. Open ends double that
    for name, difference in worst.items():
        assert difference < (0.05 if name.startswith(driver) else 0.03) * swing, name
