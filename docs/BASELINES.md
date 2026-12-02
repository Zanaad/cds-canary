# Baselines

Healthy firing rates from `python -m canary.sim.inspect --seed N --days 28` (seeds 1–3, Phase 2). Targets are the §6 healthy targets, per day.

| Rule | Target /day | Seed 1 | Seed 2 | Seed 3 |
|---|---|---|---|---|
| HYPERK_001 | 36–72 | 55.8 | 56.1 | 52.5 |
| AKI_CR_001 | 19.2–48 | 32.6 | 29.4 | 33.2 |
| HYPOGLY_001 | 12–36 | 25.6 | 24.9 | 27.0 |
| HEPPLT_001 | 1–4 | 1.4 | 3.0 | 1.5 |
| LACT_001 | 7.2–24 | 15.8 | 15.9 | 14.8 |
| AMIOTSH_001 | 0.5–2 | 1.2 | 1.4 | 1.0 |

Volume ≈ 4.3k live events/sim-day. 28 sim-days run in ~5 s (~26k events/s).

**Phenotype rates tuned from the §4 defaults** to hit these targets (`sim/params.yaml`): `hyperk_prone` 10→19%, `aki` 12→20%, `septic` 8→14%, `hit_like` 6→11%, `home_amiodarone` 4→3%.
