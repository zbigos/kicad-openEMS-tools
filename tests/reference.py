"""What straight traces do, from the line equations alone. Nothing here comes from the simulator: only numpy and the textbook.

One trace, or two alike side by side. Two carry an even and an odd mode, which do not mix: each is a line of its own, with its own
impedance and speed. At every pad there is a resistor with a capacitor across it.
"""
import numpy as np

LIGHT = 299792458e3                      # mm/s
STEP = 2e-12                             # s


def waveforms(modes, length, near, far, edge_ps, loss=0.0, end=2.5e-9):
    """(time, {(end, trace): V}) for a step of 1 V behind the first near load.

    modes: one (impedance, er_eff), or the even and the odd one. near, far: a list with (ohm, farad) for each trace.
    loss: conductivity over permittivity of the laminate, in 1/s, which damps a wave by exp(-loss t / 2)."""
    count, n = len(near), 2 ** 15        # 65 ns: long enough for anything to die out
    omega = np.maximum(2 * np.pi * np.fft.rfftfreq(n, STEP), 1e3)              # not 0, where the formulas divide by it
    turn = np.eye(1) if count == 1 else np.array([[1, 1], [1, -1]]) / np.sqrt(2)
    own, across = np.zeros((len(omega), count, count), complex), np.zeros((len(omega), count, count), complex)
    for k, (impedance, er) in enumerate(modes):
        lossy = omega - 1j * loss                                            # the laminate leaks, the copper does not
        phase = np.sqrt(omega * lossy) * length * np.sqrt(er) / LIGHT
        impedance = impedance * np.sqrt(omega / lossy)
        shape = np.outer(turn[:, k], turn[:, k])
        own += (1 / (1j * impedance * np.tan(phase)))[:, None, None] * shape
        across += (-1 / (1j * impedance * np.sin(phase)))[:, None, None] * shape
    loads = [np.array([np.diag([1 / ohm + 1j * w * farad for ohm, farad in side]) for w in omega]) for side in (near, far)]
    whole = np.block([[own + loads[0], across], [across, own + loads[1]]])
    push = np.zeros((len(omega), 2 * count, 1), complex)
    push[:, 0, 0] = 1 / near[0][0]
    answer = np.linalg.solve(whole, push)[:, :, 0].T
    grid = np.arange(n) * STEP
    long = edge_ps * 1e-12 / 0.59                                            # half a cosine, 0 to 100 %
    slope = np.where(grid < long, np.pi / 2 / long * np.sin(np.pi * grid / long), 0.0)
    steps = np.cumsum(np.fft.irfft(answer * np.fft.rfft(slope), n), axis=1) * STEP
    keep = grid <= end
    return grid[keep], {(side, trace): steps[side * count + trace][keep] for side in (0, 1) for trace in range(count)}


def step_of_run(run, edge_ps):
    """The same from a finished simulation: {port: V} for a step of 1 V, from the pulse that was simulated."""
    n = 2 ** 15
    grid = np.arange(n) * STEP
    source = np.fft.rfft(np.interp(grid, run.time, run.source, right=0.0))
    known = (np.abs(source) > 1e-2 * np.abs(source).max()) & (np.fft.rfftfreq(n, STEP) <= run.info["fmax_ghz"] * 1e9)
    long = edge_ps * 1e-12 / 0.59
    slope = np.fft.rfft(np.where(grid < long, np.pi / 2 / long * np.sin(np.pi * grid / long), 0.0))
    keep, out = grid <= run.time[-1], {}
    for name, volts in run.voltage.items():
        h = np.zeros_like(source)
        h[known] = np.fft.rfft(np.interp(grid, run.time, volts, right=0.0))[known] / source[known]
        out[name] = (np.cumsum(np.fft.irfft(h * slope, n)) * STEP)[keep]
    return grid[keep], out
