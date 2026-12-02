import math

import numpy as np

from canary.detect.manager import DEFAULTS
from canary.detect.poisson import Cusum, Silence, tail
from canary.detect.ratio import BinomialCusum
from canary.metrics.baselines import psi, psi_reference

RNG = np.random.default_rng(14)


def test_cusum_arl_and_drop():  # §14, at λ0 = 5/h
    lam = 5.0
    for rho, name in ((2.0, "cusum_up"), (0.4, "cusum_down")):
        lengths = []
        for _ in range(200):
            c, n = Cusum(rho), 1
            while not c.update(RNG.poisson(lam), lam, DEFAULTS[name]):
                n += 1
            lengths.append(n)
        assert np.mean(lengths) >= 2000, name
    hits = 0
    for _ in range(200):
        c = Cusum(0.4)
        hits += any(
            c.update(RNG.poisson(0.3 * lam), lam, DEFAULTS["cusum_down"])
            for _ in range(12)
        )
    assert hits >= 190


def test_silence_tail_and_psi():
    lam, sil, hours = 1.5, Silence(), 0
    while sil.update(0, lam) < DEFAULTS["silence"]:
        hours += 1
    assert hours + 1 == math.ceil(-math.log(1e-3) / lam)
    x = round(6 * 2.3)  # a 6× spike is caught in the same bucket
    assert tail(x, 2.3)[0] >= DEFAULTS["tail_up"] and x >= 5
    mg_dl = RNG.normal(125, 25, 2000)
    assert psi(*psi_reference(mg_dl), list(mg_dl / 18.016)) > DEFAULTS["distribution"]


def test_ratio_quiet_under_surge_and_catches_3x():  # §14, p0 = 4% of ~60 evaluations/h
    p0, n, h = 0.04, 60, DEFAULTS["ratio_up"]
    quiet = 0
    for _ in range(500):
        up, down = BinomialCusum(p0, 2.0), BinomialCusum(p0, 0.4)
        m = RNG.poisson(1.4 * n, 72)
        quiet += not any(
            up.update(k, b, h) | down.update(k, b, h)
            for k, b in zip(RNG.binomial(m, p0), m)
        )
    assert quiet >= 495
    hits = 0
    for _ in range(200):
        up, m = BinomialCusum(p0, 2.0), RNG.poisson(n, 6)
        hits += any(up.update(k, b, h) for k, b in zip(RNG.binomial(m, 3 * p0), m))
    assert hits >= 190
