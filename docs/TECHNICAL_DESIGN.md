# CDS Canary — Technical Design

Monitoring for hospital clinical decision support (CDS) alert rules, treated like production services. A simulated hospital runs through six alert rules; monitors watch the rules and their input data; faults are injected on purpose and the system must detect and explain them.

> **Educational simulation only.** Synthetic data, illustrative rules, no clinical use. The disclaimer appears in the UI, the README and every rule file.

This document describes what is built. Details live in the files each section points to. When a decision changes, update it here.

## 1. Why

Alert rules break silently when codes, mappings, feeds or rule settings change, and clinicians usually notice before any monitor does. Counting alerts alone is slow and noisy. CDS Canary watches four layers, linked by a lineage graph (feed → code → value set → concept → rule):

| Layer | Watches | Detects within |
|---|---|---|
| Execution | rule errors, skipped evaluations | ~15 sim-min |
| Input data | unknown codes, nulls, units, delays, volume, value distribution | 15–60 sim-min |
| Output | each rule's firing count and ratio | hours to days |
| Config | rule and value-set changes | immediately |

## 2. Scope

**Built:** simulated hospital, replay engine, six YAML rules, monitors, incidents, 8 faults plus 1 harmless control, triage model with template summaries, live dashboard, evaluation report, Docker.

**Not built (stretch):** LLM summaries (Groq), Grafana, real-data calibration, end-to-end browser tests.

## 3. Architecture

- **Backend:** Python 3.12, FastAPI, one process. The engine runs in a worker thread, so the API never blocks.
- **Storage:** SQLite. Live metrics stay in memory (NumPy).
- **Frontend:** React + TypeScript (Vite, Tailwind, shadcn/ui, Recharts), with live updates over SSE.
- **Packaging:** one Docker image; FastAPI serves the dashboard too.

**Life of an event:** generate → apply active faults → map code to concept → evaluate rules → count metrics → every 15/60 sim-min: run monitors → group signals into incidents → triage → push to the dashboard.

## 4. Data

- **Synthetic only:** a 400-bed hospital with lab, pharmacy and admission feeds, using LOINC and RxNorm codes. Parameters are in `sim/params.yaml`.
- **Deterministic:** sim time is integer minutes; randomness comes only from `sim/rng.py`. The same seed gives the same hospital.
- **Speed:** about 4.3k events per sim-day; 28 sim-days must replay in under 15 s.
- **Seeds:**

  | Use | Seeds |
  |---|---|
  | Calibration | 1–20 |
  | Training | 1–40 |
  | Demo | 42 |
  | Tests | 201–203 |
  | Evaluation (never tuned on) | 101–120 |

## 5. Data models

In `models.py`. Per-event types are plain dataclasses, for speed; API-facing types (signals, incidents, faults) are Pydantic models. Events carry `fault_tags` as ground truth, which monitors must never read.

## 6. Terminology and rules

- **Value sets** (`config/valuesets.yaml`) map codes to concepts. They are versioned, and units are never converted, as in real naive rules.
- **Rules** (`config/rules/*.yaml`) are versioned, read-only in the UI, and built only from a fixed set of condition types (no `eval`).

| Rule | Fires when |
|---|---|
| HYPERK_001 | potassium > 6.0 |
| AKI_CR_001 | creatinine rises ≥ 0.3 within 48 h |
| HYPOGLY_001 | glucose < 70 |
| HEPPLT_001 | on heparin and platelets halved |
| LACT_001 | lactate ≥ 4.0 |
| AMIOTSH_001 | long-term amiodarone without a TSH test in a year |

## 7. Replay and detection

- **Replay:** start → 28 sim-days of headless warm-up (learn normal) → live at 5–360 sim-min per second. Faults are blocked during warm-up.
- **Baselines** are learned in warm-up and never refit, so a broken rule is always compared with its healthy self.
- **Monitors** (`detect/`) compare 15/60-min windows against the baselines: statistical tests on counts and rates, plus a config check that replays the last 7 days with old and new rule versions.
- **Thresholds** come only from `make calibrate`, on healthy seeds 1–20 (`config/calibration.json`). Never edit them by hand.
- **Population shift:** if firing rises only because there are more patients and the inputs look healthy, it becomes a notice, not a malfunction.

## 8. Incidents

- **Grouping:** signals that affect the same rules within 3 h are grouped into one incident.
- **Contents:** each incident names a root (the most upstream broken node) and lists the affected and at-risk rules.
- **Severity:** SEV1–SEV3. Only SEV1/SEV2 open incidents.
- **Lifecycle:** open → acknowledged → resolved. An incident resolves itself after 2 h with no active signal.

## 9. Faults

Injected live, reversible, journaled (seed + journal reproduces the run). Code in `pipeline/faults.py`.

| Fault | Example |
|---|---|
| CODE_REMAP | potassium arrives under a new local code |
| MISSING_FIELD | 80% of creatinine values are empty |
| UNIT_MISMATCH | glucose switches to mmol/L |
| THRESHOLD_MUTATION | rule threshold 6.0 → 60 |
| FEED_INTERRUPTION | lab interface down |
| LATENCY | lab results delayed 4 h |
| TERMINOLOGY_DRIFT | amiodarone code mapping broken |
| PARTIAL_INGESTION | 40% of lab messages lost |
| CENSUS_SURGE | control: +40% patients, nothing broken |

## 10. AI

- **Triage:** a scikit-learn model (`ai/model.joblib`, built by `make train`) predicts the fault type of each incident from monitor outputs only. The prediction is provisional for 60 sim-min, then frozen. If the model is missing, a fixed decision table is used.
- **Summaries:** templates filled from the evidence. They are checked for invented numbers, unknown ids and any clinical wording.

## 11. API

REST under `/api` (replay control, overview, rules, incidents, faults, evaluation), live SSE at `/api/stream`, Prometheus at `/metrics`. Errors use `{"error": {"code", "message", "details"}}`.

## 12. Repo and phases

`backend/canary/` (engine and API) · `frontend/src/` (dashboard) · `docs/` (this file, `EVALUATION.md`).

| Make target | Does |
|---|---|
| `dev` · `test` · `lint` | run locally, test, lint |
| `docker` · `demo` | start in Docker |
| `calibrate` · `train` · `eval` | thresholds · triage model · evaluation report |
| `eval-quick` | short evaluation on seeds 101–103 |
| `lock` | re-pin `backend/constraints.txt` after an upgrade |

| Phase | Done when |
|---|---|
| 1 Setup | `make dev`, `make test`, Docker work |
| 2 Sim + rules | stable golden hash; 28 days < 15 s |
| 3 Monitors | 0 false incidents on healthy test seeds |
| 4 Faults + incidents | every fault detected on seed 201 |
| 5 Dashboard | demo runs in the browser |
| 6 AI | triage trained; app works without the model |
| 7 Evaluation | `make eval` regenerates `docs/EVALUATION.md` |

## 13. Dashboard

Pages: Overview, Rules, Rule detail, Chaos (inject faults), Incidents, Incident detail, Evaluation. Dark theme; status is shown as text plus color.

## 14. Evaluation and tests

- **Evaluation** (`make eval`, seeds 101–120): per seed, 14 healthy days plus one 72 h run per fault. It measures detection rate, time to detect, false alarms and triage accuracy, against two simple comparators: a statistical control chart, and "no alert in 24 h". It writes `docs/EVALUATION.md` (every table) and the Evaluation page; the README keeps only a short summary, so the tables live in one place.
- **Tests** (`make test`): determinism, rule logic, monitor math, every fault detected, no false alarms on healthy runs, monitors never reading the ground truth, API.

## 15. Do not build

Real patient data or EHR connections, login, Kafka/Postgres/k8s, a rule editor, a chatbot, clinical advice.

## 16. Environment

`CANARY_HOST` (127.0.0.1), `CANARY_PORT` (8000), `CANARY_DB_PATH` (`./data/canary.db`), `CANARY_DEFAULT_SEED` (42), `CANARY_WARMUP_DAYS` (28).
