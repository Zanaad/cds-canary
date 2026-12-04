# CDS Canary

> **Educational simulation only.** Synthetic data, illustrative rules, no clinical use, no connection to real systems.

Hospital clinical decision support (CDS) alerts break silently when codes, mappings, feeds or rule configurations change, and the break is usually found by clinicians, not by monitoring. CDS Canary monitors a simulated hospital's alert rules the way an SRE team monitors production services. It watches four layers and links them through a lineage graph (feed → code → value set → concept → rule):

| Layer | Watches | Typical detection |
|---|---|---|
| Execution | rule errors and skipped evaluations | ≤ 15 sim-min |
| Data contracts | mapping, nulls, units, lag, volume, distribution per feed and concept | 15–60 sim-min |
| Output | each rule's firing count and firing ratio against a learned baseline | hours–days |
| Config | rule and value-set versions: guardrails and a 7-day canary backtest | immediate |

Signals become incidents with a root cause on the lineage graph, a blast radius, a triage of the probable fault type and a summary filled from the evidence. Faults are injected on purpose and replayed deterministically, so every detection can be scored against the ground truth.

Design, including the reasons behind each decision: [docs/TECHNICAL_DESIGN.md](docs/TECHNICAL_DESIGN.md) · evaluation: [docs/EVALUATION.md](docs/EVALUATION.md)

## Quickstart

```sh
docker compose up --build   # http://127.0.0.1:8000, then Start replay (28 sim-days of warm-up take ~15 s)
make dev                    # backend :8000 + Vite :5173 (needs Python 3.12, Node 22)
make test                   # backend pytest + frontend Vitest
```

| Make target | What it does |
|---|---|
| `dev` · `test` · `lint` | run locally, test, lint (ruff, tsc, Prettier) |
| `docker` · `demo` | one-command start in Docker |
| `calibrate` | detector thresholds from healthy seeds 1–20 → `backend/canary/config/calibration.json` |
| `train` | triage model on seeds 1–40 → `backend/canary/ai/model.joblib` and `model_card.md` (~2 min) |
| `eval` · `eval-quick` | the evaluation below on seeds 101–120 → `docs/EVALUATION.md` (a few minutes); quick smoke run on 3 seeds |

## Architecture

```mermaid
flowchart LR
  subgraph Engine["Replay engine (one process, deterministic per seed)"]
    G[Synthetic hospital<br/>lab · pharmacy · ADT] --> F[Fault stages<br/>journaled, reversible]
    F --> N[Normalizer<br/>versioned value sets] --> R[Rule engine<br/>6 YAML rules]
    R --> M[15/60-min metric buckets<br/>NumPy ring buffers]
    M --> D[Detectors<br/>execution · contracts · output · config]
    D --> I[Incidents<br/>lineage root, blast radius]
    I --> T[Triage + template summary]
  end
  Engine -- REST + SSE --> UI[React dashboard]
  Engine --> DB[(SQLite, WAL)]
  Engine --> P[/metrics Prometheus/]
```

FastAPI serves the API, the SSE stream and the built dashboard from one container. The engine runs in a worker thread, so the event loop never blocks. Detectors, incidents and triage never see the injected faults; a test scans the source to enforce this.

## Evaluation

Reproduce with `make eval`. It runs the healthy, fault and surge scenarios on seeds 101–120, which are never used for calibration or training, and rewrites `docs/EVALUATION.md` and the tables below. The Evaluation page in the dashboard shows the same results.

<!-- eval:start -->
_From `docs/EVALUATION.md` (2026-12-04, `make eval`):_

### Detection within 72 h, by fault type

| Fault | Runs | Detection rate (95% CI) | Median time to detect | p90 | Missed alerts | Spurious alerts |
|---|---|---|---|---|---|---|
| CODE_REMAP | 20 | 100% (84%–100%) | 98 min | 22.1 h | 48 | 0 |
| MISSING_FIELD | 20 | 85% (64%–95%) | 2.2 h | 8.2 h | 115 | 0 |
| UNIT_MISMATCH | 20 | 100% (84%–100%) | 30 min | 3.8 h | 0 | 276 |
| THRESHOLD_MUTATION | 20 | 100% (84%–100%) | 0 min | 15.7 h | 15 | 53 |
| FEED_INTERRUPTION | 20 | 95% (76%–99%) | 2.8 h | 15.0 h | 30 | 2 |
| LATENCY | 20 | 100% (84%–100%) | 2.0 h | 3.1 h | 115 | 0 |
| TERMINOLOGY_DRIFT | 20 | 100% (84%–100%) | 11 min | 9.3 h | 0 | 0 |
| PARTIAL_INGESTION | 20 | 95% (76%–99%) | 9.2 h | 42.6 h | 740 | 49 |

Detected = a malfunction incident on the fault's lineage. Time to detect = incident open − fault start. Missed/spurious alerts: firings in the clean twin run but not the fault run (and the reverse) between onset and detection, summed over runs.

### Comparators: detected / runs · median time to detect

| Fault | CDS Canary | SPC c-chart | No firing in 24 h |
|---|---|---|---|
| CODE_REMAP | 20/20 · 98 min | 14/20 · 33.2 h | 6/20 · 51.6 h |
| MISSING_FIELD | 17/20 · 2.2 h | 12/20 · 39.8 h | 2/20 · 47.8 h |
| UNIT_MISMATCH | 20/20 · 30 min | 20/20 · 13.1 h | 0/20 · — |
| THRESHOLD_MUTATION | 20/20 · 0 min | 19/20 · 27.0 h | 6/20 · 21.2 h |
| FEED_INTERRUPTION | 19/20 · 2.8 h | 8/20 · 29.2 h | 12/20 · 20.6 h |
| LATENCY | 20/20 · 2.0 h | 12/20 · 42.2 h | 19/20 · 15.8 h |
| TERMINOLOGY_DRIFT | 20/20 · 11 min | 7/20 · 29.2 h | 3/20 · 23.5 h |
| PARTIAL_INGESTION | 19/20 · 9.2 h | 17/20 · 28.2 h | 16/20 · 25.1 h |

SPC: c-chart on daily firing counts per rule with the 4 Western Electric tests, centred on the learned baseline. Naive: a rule has not fired for 24 h. Comparator alarms count only on rules downstream of the broken node.

### False alarms

| Scenario | Runs | Rule-days | Malfunction incidents | Per 100 rule-days | Population-shift notices | SPC alarms / 100 rule-days | Naive alarms / 100 rule-days |
|---|---|---|---|---|---|---|---|
| healthy | 20 | 1680 | 2 | 0.12 | 1 | 3.99 | 8.57 |
| surge | 20 | 360 | 1 | 0.28 | 1 | — | — |

Healthy: no fault. Surge: census ×1.2–1.6, nothing broken (the negative control).

### Triage on detected incidents

| Method | Incidents | Accuracy | Macro-F1 |
|---|---|---|---|
| classifier | 155 | 0.968 | 0.968 |
| decision table | 155 | 0.865 | 0.889 |

Model triage-7d5ff34e, trained on seeds 1–40; features frozen at incident open + 60 sim-min.
<!-- eval:end -->

## Limitations

- Everything is simulated: the hospital, the codes in use, the rules and the volumes. No real alert logs were used, so the rates above are not evidence of real-world performance.
- The faults and the detectors were designed by the same author. The evaluation shows that these kinds of faults are caught in this simulator. It says nothing about failure modes that were not imagined.
- The triage classifier learns this simulator's fault signatures; its real-world accuracy is unknown.
- Low-volume rules (about one firing a day) cannot be monitored by their output alone. Coverage for them comes from the input and config layers.
- Single process, no authentication, no persistence of engine state across restarts.

## Who benefits, who could be harmed

- **Benefits:** CDS and clinical informatics teams, who could find broken alerts in minutes instead of weeks. Patients indirectly, through fewer silently missing safety alerts.
- **Could be harmed:** if a monitor like this were trusted without validation on real data, a quiet dashboard could give false reassurance; and noisy incidents could add to alert fatigue for the teams that run it. It must never be used to make or change clinical decisions; it shows no clinical advice.

## Next month

- Read-only ingestion of real alert logs (firing counts and rule versions) to calibrate baselines on real volumes.
- Pre-deployment rule tests in CI: run the canary backtest on every rule or value-set change before it ships.
- FHIR/HL7 adapters for the feeds, and authentication for multi-team use.
- An LLM narrator (Groq), gated by the existing grounding checks.

## AI-tool disclosure

Large parts of the code and documentation were written with the help of Claude Code (Anthropic's AI coding assistant), working from the author's design and instructions; the author reviewed and committed every change.

## Data and library attribution

- All patients and events are synthetic, generated from seeds. No real or de-identified patient data is used.
- This material contains content from LOINC® (https://loinc.org). LOINC is copyright © Regenstrief Institute, Inc. and the LOINC Committee and is available at no cost under the license at https://loinc.org/license. Medication codes are from RxNorm, produced by the U.S. National Library of Medicine.
- Backend: FastAPI, Starlette, Uvicorn, Pydantic, SQLAlchemy, NumPy, SciPy, scikit-learn, PyYAML. Frontend: React, Vite, Tailwind CSS, shadcn/ui, Recharts, TanStack Query, Zustand, React Router, lucide-react, Inter and JetBrains Mono fonts.

License: MIT (see [LICENSE](LICENSE)).
