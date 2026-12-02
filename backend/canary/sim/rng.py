from zlib import crc32

import numpy as np


def rng(seed: int, name: str, index: int = 0) -> np.random.Generator:
    return np.random.default_rng(
        np.random.SeedSequence([seed, crc32(name.encode()), index])
    )
