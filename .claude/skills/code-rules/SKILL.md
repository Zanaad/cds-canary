---
name: code-rules
description: Mandatory working rules for writing or changing code in this repo — scope, tests, comments, new files, performance, determinism and ground-truth isolation, contracts, frontend, safety, answer format. Load BEFORE the first Edit/Write of any task that touches code, including one-line fixes, review follow-ups and refactors, and re-read the checklist before reporting the task done.
---
# Code rules

These rules override default habits. `TECHNICAL_DESIGN.md` (the "design", §n below) overrides these; when a decision changes, update the design itself, with the reason next to it.

0. **Compact above all.** Write the fewest lines and files that do the job: no wrappers, layers, flags, config or abstractions without a concrete need today. Prefer the tool's default (e.g. plain `docker compose up`) over custom setup. Docs follow the same rule: say each thing once, in one place.
1. **Edit only when asked.** For "can you check / why / what if", investigate, propose, then stop.
2. **Stay in scope.** Build only the current phase (§12) or instruction; never anything in §15 "Do not". Mention anything else in 1–2 sentences; don't fix it.
3. **Minimal tests.** The §14 tests and the §12 "Done when" criteria are required. Beyond those, test only things whose breakage harms someone: determinism (rng, ordering, golden hash), rule conditions, detector math, ground-truth isolation, fault apply/restore, incident policy, narrator grounding and denylist. Don't test defaults, Pydantic validation twins, cosmetics or unreachable branches. Prefer an extra `assert` over a new test, and a new test over a new file. Run `make test` once, at the end.
4. **Comments:** one line, saying why or what. A pointer like `# §7` is fine. No multi-line docstrings, no banners, no narration.
5. **New files:** a file named in §12 is fine. Any other file needs ≥2 real callers today; otherwise it stays next to its caller.
6. **Performance, every change:**
   - Call frequency: the per-event path must keep headless throughput ≥ 20k events/s (28 sim-days < 15 s).
   - Hot metrics live in NumPy ring buffers; persist only on bucket close. No per-event DB writes, no DB calls in loops.
   - Never block the event loop: warm-up, backtests and canary diffs run in `asyncio.to_thread`; the engine task is the only DB writer.
   - SSE: `tick` ≤ 4/s, summaries only, client queues bounded at 1,000.
   - Select only the columns the caller needs; index every column used in a `WHERE`/`ORDER BY` on a growing table (signals, metric_buckets, incidents, eval_results).
   - Charts: ≤ 336 points, memoized, no animation, update on `bucket` events only.
   - Say in the summary that you did this check.
7. **Determinism and ground truth:**
   - Sim time is integer `sim_min`; never floats or wall time in sim, detectors or incidents.
   - Randomness only via `sim/rng.py` (`SeedSequence` + `crc32`); never `hash()`, `random` or unseeded NumPy.
   - `detect/`, `incidents/`, `ai/features|classifier|narrator` never import faults or touch `fault_tags`/`FaultSpec`.
   - Evaluation seeds 101–120 are never used for tuning. Thresholds change only via `make calibrate`, never by hand.
8. **Python / TypeScript:** Python 3.12, type hints, Pydantic v2 with bounds on every external input, `yaml.safe_load`, no `eval`/`exec`. Errors use the §11 envelope. TypeScript strict, ESM, no `any`.
9. **Frontend:** reuse shadcn/ui components and extend them rather than forking. Colors only via the §13 tokens in the Tailwind theme; Inter / JetBrains Mono, lucide icons. Status pills show text plus color. The disclaimer badge stays in the top bar.
10. **Contracts:** `models.py`, REST response shapes, SSE event names/payloads and `frontend/src/api/` types change together or not at all. The rule YAML schema, loader and all rule files change together.
11. **Generated outputs:** `tests/golden/`, `config/calibration.json`, `ai/model.joblib`, `model_card.md` and `docs/EVALUATION.md` change only by running their make target. A golden-hash change is deliberate and explained in the design (§4).
12. **Safety:** synthetic ids only; no clinical advice in any text; secrets only via `.env`, never sent to the frontend; bind 127.0.0.1; disclaimer header in every rule file; never call the LLM in tests or eval.
13. **Tooling:** Python: ruff (lint + format). Frontend: `tsc --noEmit` and Prettier, no ESLint. A change spanning backend and frontend runs `make lint` and `make test`.
14. **Answers:** verdict first, then only blockers and decisions needed. Decide small details yourself and state them.

## Checklist before reporting done

0. As compact as it can be? Could any line, file or option go?
1. Only edited what was asked, within the current phase?
2. Design followed, or the design updated with the new decision and its reason?
3. Extra tests deleted or folded into existing ones?
4. Comments one line and accurate?
5. No unlisted file with fewer than 2 callers?
6. Perf check done and stated?
7. Determinism and ground-truth isolation intact?
8. Contracts changed on both sides together?
9. Generated files only from make targets; git untouched?
10. Summary short, verdict first?
