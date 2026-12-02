# Decisions

Deviations from and additions to `TECHNICAL_DESIGN.md`.

- **Steady-state census at the epoch (Phase 2).** The design doesn't say how the hospital starts. Starting empty would put a 1–2 week census ramp into the warm-up baselines. The generator instead creates a Poisson(400) census at `sim_min 0` with length-biased stays already in progress. Their pre-epoch events are imported in the first hourly batch as `historical` (ingest at 0), so they fill patient state but never trigger rules or count in metrics.
- **Golden hash regeneration.** No make target is defined for it; regenerate deliberately with `python -m canary.sim.inspect --golden > tests/golden/seed42.sha256` and log the reason here.
