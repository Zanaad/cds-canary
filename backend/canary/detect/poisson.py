import math

from scipy.stats import poisson

LN10 = math.log(10)


def tail(x: int, lam: float) -> tuple[float, float]:
    """−log10 p for P(X ≥ x) and P(X ≤ x) under Poisson(λ0)."""
    return -poisson.logsf(x - 1, lam) / LN10, -poisson.logcdf(x, lam) / LN10


class Cusum:
    """Poisson CUSUM for a rate change to ρ·λ0; raises once above h, re-arms below h/2."""

    def __init__(self, rho: float):
        self.log_rho, self.rho, self.S, self.armed = math.log(rho), rho, 0.0, True

    def update(self, x: int, lam: float, h: float) -> bool:
        self.S = max(0.0, self.S + x * self.log_rho - (self.rho - 1) * lam)
        if self.S < h / 2:
            self.armed = True
        fired = self.armed and self.S > h
        if fired:
            self.armed = False
        if (
            not self.armed
        ):  # bounded after an alarm, so recovery shows within hours (docs/DECISIONS.md)
            self.S = min(self.S, h)
        return fired


class Silence:
    """Expected firings missed since the last one; s = −log10 exp(−Λ)."""

    def __init__(self):
        self.Lambda = 0.0

    def update(self, x: int, lam: float) -> float:
        self.Lambda = 0.0 if x > 0 else self.Lambda + lam
        return self.Lambda / LN10
