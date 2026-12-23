"""Impedance and effective permittivity of traces, from the textbook. Lengths in mm.

Hammerstad and Jensen 1980 for one microstrip, Kirschning and Jansen 1984 for two (both at low frequency), and
Wheeler 1978 for a stripline halfway between its planes.
"""
import math

ETA = 376.73


def _single(u, er):
    a = 1 + math.log((u**4 + (u / 52) ** 2) / (u**4 + 0.432)) / 49 + math.log(1 + (u / 18.1) ** 3) / 18.7
    b = 0.564 * ((er - 0.9) / (er + 3)) ** 0.053
    er_eff = (er + 1) / 2 + (er - 1) / 2 * (1 + 10 / u) ** (-a * b)
    f = 6 + (2 * math.pi - 6) * math.exp(-((30.666 / u) ** 0.7528))
    return ETA / (2 * math.pi * math.sqrt(er_eff)) * math.log(f / u + math.sqrt(1 + 4 / u**2)), er_eff


def _wider(width, height, thickness, er):
    """Width over height, with the extra width that stands for the thickness."""
    t, u = thickness / height, width / height
    extra = t / math.pi * math.log(1 + 4 * math.e / t * math.tanh(math.sqrt(6.517 * u)) ** 2)
    return u + extra * (1 + 1 / math.cosh(math.sqrt(er - 1))) / 2


def microstrip(width, height, thickness, er):
    return _single(_wider(width, height, thickness, er), er)


def microstrip_pair(width, gap, height, thickness, er):
    """((impedance, er_eff) of the even mode, the same of the odd mode): both traces driven alike, and oppositely."""
    u, g = _wider(width, height, thickness, er), gap / height
    g -= u - width / height                                             # what the traces gain, the gap loses
    z, e = _single(u, er)
    v = u * (20 + g**2) / (10 + g**2) + g * math.exp(-g)
    even_e = _single(v, er)[1]
    ao = 0.7287 * (e - (er + 1) / 2) * (1 - math.exp(-0.179 * u))
    bo = 0.747 * er / (0.15 + er)
    co = bo - (bo - 0.207) * math.exp(-0.414 * u)
    do = 0.593 + 0.694 * math.exp(-0.562 * u)
    odd_e = ((er + 1) / 2 + ao - e) * math.exp(-co * g**do) + e

    q1 = 0.8695 * u**0.194
    q2 = 1 + 0.7519 * g + 0.189 * g**2.31
    q3 = 0.1975 + (16.6 + (8.4 / g) ** 6) ** -0.387 + math.log(g**10 / (1 + (g / 3.4) ** 10)) / 241
    q4 = 2 * q1 / q2 / (math.exp(-g) * u**q3 + (2 - math.exp(-g)) * u**-q3)
    q5 = 1.794 + 1.14 * math.log(1 + 0.638 / (g + 0.517 * g**2.43))
    q6 = 0.2305 + math.log(g**10 / (1 + (g / 5.8) ** 10)) / 281.3 + math.log(1 + 0.598 * g**1.154) / 5.1
    q7 = (10 + 190 * g**2) / (1 + 82.3 * g**3)
    q8 = math.exp(-6.5 - 0.95 * math.log(g) - (g / 0.15) ** 5)
    q9 = math.log(q7) * (q8 + 1 / 16.5)
    q10 = q4 - q5 / q2 * math.exp(q6 * math.log(u) * u**-q9)
    even = z * math.sqrt(e / even_e) / (1 - q4 * math.sqrt(e) * z / ETA)
    odd = z * math.sqrt(e / odd_e) / (1 - q10 * math.sqrt(e) * z / ETA)
    return (even, even_e), (odd, odd_e)


def stripline(width, height, thickness, er):
    """`height` is the dielectric above and below the trace, the same on both sides."""
    room = 2 * height
    x = thickness / (room + thickness)
    m = 2 / (1 + 2 / 3 * x / (1 - x))
    extra = x / math.pi / (1 - x) * (1 - 0.5 * math.log(
        (x / (2 - x)) ** 2 + (0.0796 * x / (width / (room + thickness) + 1.1 * x)) ** m))
    k = 8 / math.pi / (width / room + extra)
    return 30 / math.sqrt(er) * math.log(1 + k / 2 * (k + math.sqrt(k**2 + 6.27))), er
