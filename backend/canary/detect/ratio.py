import math


class BinomialCusum:
    """CUSUM on fired/eligible against p1 = factor·p0; raises once above h, re-arms below h/2."""

    def __init__(self, p0: float, factor: float):
        p1 = min(p0 * factor, 0.999)
        self.a, self.b = math.log(p1 / p0), math.log((1 - p1) / (1 - p0))
        self.S, self.armed = 0.0, True

    def update(self, k: int, n: int, h: float) -> bool:
        if n == 0:  # §7: skip empty buckets
            return False
        self.S = max(0.0, self.S + k * self.a + (n - k) * self.b)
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
