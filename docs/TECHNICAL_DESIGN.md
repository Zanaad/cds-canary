# CDS Canary — Technical Design
 
SRE for hospital clinical decision support (CDS) alert rules: replay a synthetic hospital through YAML alert rules, monitor rules and their data like production services, inject faults live, detect + explain them, and measure how well that works.
 
> **Educational simulation only.** Synthetic data, illustrative rules, no clinical use, no connection to real systems. Show this disclaimer in the UI top bar, README and every rule file.
 
**For Claude Code:** implement phases in order (§12); a phase is done only when its acceptance criteria pass. Follow decisions as written; log any deviation in `docs/DECISIONS.md`. Respect §15 (do not implement).
 
---
 
## 1. Why this design
 
Real CDS alerts break silently when codes, mappings, feeds or rule configs change, and are usually found by users, not monitors. Watching firing counts alone is slow (low-volume rules) and noisy. So CDS Canary watches **four layers** and links them through a **lineage graph**:
 
| Layer | Watches | Typical detection |
|---|---|---|
| L0 Execution | rule errors / skipped evaluations | ≤ 15 sim-min |
| L1 Data contracts | each feed and concept: mapping, nulls, units, lag, volume, distribution | 15–60 sim-min |
| L2 Output | each rule's firing count and firing ratio | hours–days |
| L3 Config | rule and value-set version changes | immediate |
 
Deterministic replay + fault injection gives exact ground truth, which makes a real evaluation possible.
 
## 2. Scope
 
**MVP (must build)**
1. Seeded synthetic hospital (lab, pharmacy, ADT feeds; LOINC/RxNorm codes)
2. Replay engine: start/pause/resume/reset/speed, 28-day headless warm-up
3. Versioned terminology registry (value sets, units, plausible ranges)
4. Rule engine: 6 YAML rules, closed set of condition types (no `eval`)
5. Metrics: 15-min and 60-min buckets per rule/concept/feed
6. Detectors (§7) + rule-change canary backtest
7. Lineage graph, incident correlation, severity, lifecycle
8. 8 faults + 1 negative control, reversible and journaled
9. AI triage: fault-type classifier + decision-table fallback; template narratives
10. React dashboard + SSE live updates
11. `make eval` reproducible evaluation report
12. Docker one-command start; `/metrics` Prometheus endpoint
**Stretch (in order):** Groq LLM narratives · unknown-code mapping suggestion · Prometheus+Grafana compose profile · eICU-demo calibration script · lineage graph page · Playwright e2e · BOCPD comparator.
 
**Roadmap (not now):** real alert-log ingestion (read-only), pre-deployment rule tests in CI, FHIR/HL7 adapters, auth/multi-tenant.
 
## 3. Architecture
 
| Concern | Decision |
|---|---|
| Backend | Python 3.12, FastAPI, Pydantic v2, single process; one asyncio engine task owns all mutable state |
| Streaming | In-process pipeline. No Kafka/Redis |
| Storage | SQLite (SQLAlchemy 2, WAL, engine is the only writer); hot metrics in NumPy ring buffers |
| Realtime | SSE |
| Frontend | React 18 + TS + Vite, Tailwind, shadcn/ui, Recharts, TanStack Query, Zustand, lucide-react |
| Stats/ML | NumPy, SciPy, scikit-learn |
| LLM (stretch) | Groq free tier via `openai` SDK (`base_url=https://api.groq.com/openai/v1`) |
| Packaging | Multi-stage Dockerfile; backend serves built frontend on :8000 |
 
```mermaid
flowchart LR
  GEN[Synthetic hospital<br/>lab · pharmacy · ADT] --> FI[Fault stages]
  FI --> Q[Ingest queue<br/>ordered by ingest_time]
  Q --> N[Normalizer<br/>code→concept] --> C[Contract checks] --> RE[Rule engine]
  RE <--> PS[(Patient state)]
  Q --> BUF[(7-day raw buffer)]
  C --> M[Metric buckets]
  RE --> M
  M --> D[Detectors] --> I[Incident manager]
  L[Lineage graph] --> I
  I --> AI[Triage + narrative] --> I
  M & I --> DB[(SQLite)]
  I & M --> SSE[SSE] --> UI[Dashboard]
  UI -->|inject fault| API[REST] --> FI
  M --> P[/metrics]
```
 
**Life of an event:** generate → fault stages → release in `(ingest_time, seq)` order → normalize (`concept_id` or UNMAPPED) and append raw event to buffer → per-event contract counters → matching rules evaluate → bucket counters → on bucket close: persist, run detectors → signals correlated into incidents → triage → SSE push.
 
## 4. Data
 
**Synthetic-first.** The eICU demo is open but uses per-stay time offsets and hospital-specific lab names without LOINC, so it can't drive a hospital-wide coded stream. Optional stretch: fit value distributions from it into `sim/params.calibrated.yaml`. The repo must run without it.
 
**Hospital defaults** (`sim/params.yaml`, tune to hit §6 firing targets; record achieved rates in `docs/BASELINES.md`):
- 400 beds, ~100 admissions/day (hour-of-day and weekday profile), LOS lognormal mean 4 d.
- Daily BMP (Na, K, Cr, glucose) and CBC at 05:00±60. Extra BMPs: Poisson(0.6/patient/day), times uniform over **08:00–22:00**, which gives ~15 K results/h by day and almost none 22:00–04:00. Detection is therefore slowest at night; the evaluation reports it by onset period.
- Phenotypes: `hyperk_prone` 10% K~N(6.2,0.5) else N(4.2,0.45) · `aki` 12% Cr +0.12–0.35/day · `hypoglycemia_prone` 8%, 50% of draws N(62,10) · `septic` 8% lactate q6h for 24 h ~LogN(ln3,0.45) · `on_heparin` 25% · `hit_like` 6% of heparin, platelets → 30–45% of baseline from day 5 · `home_amiodarone` 4%, started 30–2000 d before admission · 50% of those have a TSH in the last year (imported at admission).
- **Alternate codes are emitted** (so every listed code carries traffic):
  - 10% of potassium results use 6298-4 (blood), the rest 2823-3.
  - 15% of glucose uses 2339-0, the rest 2345-7.
  - 30% of lactate uses 32693-4, the rest 2524-7.
- **Pharmacy feed** (~950 events/day):
  - At admission: `med_active` for home meds. Amiodarone 4%, plus each of the 7 common `misc_meds` (all except vancomycin) independently at 10–25%, for ~1.3 home meds per patient.
  - `med_order` events: heparin at admission for `on_heparin` patients, plus Poisson(2/patient/day) inpatient orders, uniform 08:00–20:00, drawn from the 7 common meds + vancomycin.
  - A `med_order` makes that med active in patient state from its `event_time`, so `med_active{heparin}` (HEPPLT) sees ordered heparin.
  - All of these codes are mapped (concept `misc_meds`, no rules), so the healthy unmapped rate on pharmacy is ~0.
- Healthy noise:
  - 0.2% of lab events carry an unmapped local code from a **fixed pool of 20** (`LAB:MISC01–20`). Each code appears ~10+ times during warm-up, so none is ever "novel" live.
  - 0.1% of lab values are null.
  - `ingest_time = event_time + Gamma(2,2)` min.
- ADT: `admit`, `discharge`, `chart_open` 30 min after admit.
- **Historical data:**
  - Prior TSH results are emitted at admission as `lab_result` events with `attrs.historical=true`, `event_time` in the past and `ingest_time` equal to admission.
  - Historical events:
    1. go into patient state;
    2. never trigger rules;
    3. are excluded from all feed, concept and contract metrics (volume, lag, nulls, units, distribution, unmapped);
    4. are exempt from the 14-day patient-state limit and kept for the whole encounter.
  - Home medications are current `med_active` events at admission, with `attrs.start_sim_min` in the past.
  - **Negative `sim_min` values are valid** (they predate the epoch) for `event_time` and `start_sim_min`.
- **Census surge:** surge beds open, so capacity scales with the multiplier and the census rises proportionally (no 400-bed cap during a surge).
- Volume ≈ 4–5k events/sim-day. Headless throughput target ≥ 20k events/s.
**Determinism**
- Sim time = integer minutes since `2026-01-05T00:00Z` (`sim_min`). Never floats or wall time.
- RNG: `default_rng(SeedSequence([seed, crc32(name), index]))`. Never Python `hash()`.
- Hourly batches sorted by `(event_time, stream_id, local_seq)`, then global `seq`.
- Golden test: SHA-256 of seed 42's first 2 sim-days of raw, pre-fault events, fixed in `tests/golden/`. Serialization: one line per event, `json.dumps(ev.model_dump(), sort_keys=True, separators=(",",":"))` with floats rounded to 4 decimals, joined by `\n`, UTF-8.
- Seed ranges: calibration 1–10, training 1–40, demo 42, tests 201–203, **evaluation 101–120 (never tuned on)**.
## 5. Data models (`models.py`)
 
```python
class RawEvent(BaseModel):
    seq: int; event_id: str
    feed: Literal["lab","pharmacy","adt"]
    kind: Literal["lab_result","med_active","med_order","admit","discharge","chart_open"]
    patient_id: str; encounter_id: str
    code_system: Literal["LOINC","RXNORM","LOCAL","NONE"]; code: str | None
    value: float | None; unit: str | None
    event_time: int; ingest_time: int          # sim_min
    attrs: dict = {}                           # e.g. start_sim_min, historical
    fault_tags: list[str] = []                 # set by fault stages; ground truth — detectors must never read
 
class NormalizedEvent(RawEvent):
    concept_id: str | None; unit_ok: bool | None; plausible: bool | None
 
class RuleEvaluation(BaseModel):
    rule_id: str; rule_version: int; event_seq: int; patient_id: str; sim_min: int
    outcome: Literal["fired","not_met","suppressed","skipped_missing_input","error"]
    error_code: str | None = None
 
class Signal(BaseModel):
    signal_id: str; detector: str
    scope_type: Literal["rule","concept","feed","valueset"]; scope_id: str
    sim_min: int; statistic: float; threshold: float
    direction: Literal["up","down","none"]
    observed: float | None; expected: float | None; details: dict
    severity_hint: Literal["SEV1","SEV2","SEV3","NOTICE"]
 
class Incident(BaseModel):
    incident_id: str
    status: Literal["open","acknowledged","resolved"]
    kind: Literal["malfunction","population_shift_notice"]
    severity: Literal["SEV1","SEV2","SEV3","NOTICE"]
    title: str; root_node: str
    affected_rules: list[str]; at_risk_rules: list[str]
    affected_concepts: list[str]; affected_feeds: list[str]
    opened_sim_min: int; updated_sim_min: int; resolved_sim_min: int | None
    signal_ids: list[str]; triage: dict | None; narrative: dict | None
    merged_into: str | None = None             # set when absorbed by a feed-wide incident (§8)
 
class FaultSpec(BaseModel):
    fault_id: str; type: str; params: dict
    start_sim_min: int; end_sim_min: int | None; source: Literal["ui","scenario"]
```
 
## 6. Terminology and rules
 
**Value sets** (`config/valuesets.yaml`; verify codes on loinc.org / RxNav in Phase 1):
 
| Concept | Codes | Unit (allowed) | Plausible |
|---|---|---|---|
| potassium_serum | LOINC 2823-3, 6298-4 | mmol/L (mEq/L) | 1.5–10 |
| creatinine_serum | 2160-0 | mg/dL | 0.1–20 |
| glucose_serum | 2345-7, 2339-0 | mg/dL | 10–1500 |
| sodium_serum | 2951-2 | mmol/L (mEq/L) | 100–190 |
| platelets_blood | 777-3 | 10*3/uL (K/uL) | 1–2000 |
| hemoglobin_blood | 718-7 | g/dL | 2–25 |
| lactate | 2524-7, 32693-4 | mmol/L | 0.2–30 |
| tsh | 3016-3 | m[IU]/L (mIU/L, uIU/mL) | 0.001–200 |
| amiodarone | RxNorm 703 | — | — |
| heparin | RxNorm 5224 | — | — |
| misc_meds | RxNorm 29046 lisinopril, 6809 metformin, 83367 atorvastatin, 10582 levothyroxine, 6918 metoprolol, 4603 furosemide, 7646 omeprazole, 11124 vancomycin | — | — |
 
- Lookup `(system, code)` → concept or UNMAPPED. Units are **not converted** (mimics real naive rules, so a unit change causes a genuine alert storm that contracts catch).
- Registry is versioned. Every edit, including fault-made ones, has author `"analyst"`; the fault link lives only in the fault journal.
- **Content hash** (used for restore detection): SHA-256 of canonical JSON (sorted keys) of the *behavioral content only*.
  - Rules: `trigger`, `conditions`, `suppress`, `criticality`.
  - Value sets: `codes`, `allowed_units`, `plausible_range`.
  - Excluded: `id`, `version`, `name`, `description`, author and timestamps.
- **Severity tier of a node** = highest criticality among its downstream rules; nodes with no downstream rules (sodium, hemoglobin, misc_meds) count as **L**.
**Rule format** (one file per rule in `config/rules/`, validated at load):
 
```yaml
# EDUCATIONAL SIMULATION — NOT FOR CLINICAL USE
id: HYPERK_001
version: 1
name: Severe hyperkalemia alert
criticality: high            # high | medium | low
trigger: {event_kind: lab_result, concept: potassium_serum}
conditions:
  - {type: value_compare, op: ">", value: 6.0}
suppress: {per_patient_minutes: 720}
```
 
**Condition types (closed set, AND-ed):**
- `value_compare{op,value}`: compares the trigger value.
- `delta_from_min{concept,window_minutes,min_increase}`: trigger value minus the patient's minimum in the window.
- `ratio_to_first{concept,max_ratio}`: trigger value divided by the first value this encounter.
- `med_active{concept,min_duration_minutes?}`.
- `no_result_within{concept,window_minutes}`.
The null check applies only to rules whose trigger names a `concept` **and** that have a condition reading the trigger value (`value_compare`, `delta_from_min`, `ratio_to_first`). For those, a null trigger value gives `skipped_missing_input` (`NULL_VALUE`). An exception inside any condition gives `error` (`EVAL_EXCEPTION`, logged). Valueless triggers such as `chart_open` are never null-checked, so AMIOTSH_001 evaluates normally. No prior or first value gives `not_met`. `suppressed` = conditions met inside the suppression window; it counts as eligible, not fired.
 
**Rule library:**
 
| ID | Logic | Crit. | Healthy target | Key monitors |
|---|---|---|---|---|
| HYPERK_001 | K > 6.0, suppress 12 h | high | 1.5–3/h | unmapped(lab), volume(K), silence |
| AKI_CR_001 | Cr rise ≥ 0.3 within 48 h, suppress 24 h | high | 0.8–2/h | null(Cr), exec_errors |
| HYPOGLY_001 | glucose < 70 | high | 0.5–1.5/h | unit(glucose), distribution, tail_up, ratio |
| HEPPLT_001 | on heparin AND platelets ≤ 0.5 × first, suppress 24 h | medium | 1–4/day | volume(platelets), silence |
| LACT_001 | lactate ≥ 4.0 | medium | 0.3–1/h | volume(lactate) |
| AMIOTSH_001 | at chart_open: amiodarone ≥ 365 d AND no TSH in 365 d, suppress 7 d | low | 0.5–2/day | unmapped(pharmacy) — output monitors are slow by design |
 
Rule edits create version n+1; old versions are kept for canary diff and restore. Rules are read-only in the UI. Patient state is kept in memory, bounded to 14 days except historical events and active meds (kept for the encounter), and discharged patients are evicted after 24 h.
 
## 7. Replay and detection
 
**Replay states:** IDLE → WARMING_UP (28 sim-days headless in `asyncio.to_thread`, faults blocked) → RUNNING ⇄ PAUSED → reset → IDLE.
- Live loop: every 0.25 s wall, advance `speed` sim-min/s ∈ {5,15,**30**,60,120,360} and process up to the new sim time.
- Bucket boundaries trigger detectors.
- Detectors use sim time only, so results are independent of speed.
- UI faults apply at the next 15-min boundary and are journaled; journal + seed reproduces a run exactly.
**Buckets:**
- Contract windows: 15 min. Count buckets: 60 min, `how = (sim_min//60) % 168`.
- Per rule: evaluations, eligible (= evaluations − skipped − errors), fired, errors, skipped.
- Per concept: volume, nulls, unit violations, implausible, lag p50/p95, 20-bin histogram.
- Per feed: total, unmapped, novel codes.
- Ring buffers hold 35 days; sealed buckets are persisted.
**Baselines (from warm-up):**
```
λ0[h] = (n_h·mean_how[h] + 4·mean_hod[h%24]·weekday_factor[h//24]) / (n_h + 4),  floor 0.02
p0    = (fired+1)/(eligible+2)        # firing ratio
```
All binomial baseline rates use the same warm-up Beta(1,1) smoothing per scope: exec rate per rule, unmapped rate per feed, null rate per concept.
**Baselines are learned once in warm-up and never refit live.** Rules are read-only, so the only live edits are faults and restores. A changed rule is therefore always compared with its warm-up behavior, which is what lets the subtle 0.8×/1.25× threshold edits show up as ratio and count deviations.
**Output detectors (per rule, per 60-min bucket):**
```
tail:    p_up = P(X≥x|λ0), p_down = P(X≤x|λ0); raise if p<1e-4
         (up also needs x≥5 and x≥3λ0; down needs λ0≥5)
CUSUM:   LLR = x·ln ρ − (ρ−1)·λ0, S=max(0,S+LLR), ρ_up=2.0, ρ_down=0.4;
         raise if S>h (start 5); re-arm when S<h/2
silence: Λ = Σλ0 since last firing; raise if exp(−Λ) < 1e-3
         (≈6.9 expected firings missed: ~4.6 h for HYPERK, ~7 days for AMIOTSH)
ratio:   binomial CUSUM on fired/eligible, p1 = 2p0 (up) or 0.4p0 (down); skip n=0
```
 
**Contract detectors.** Count-floored detectors use a **sliding 60-min window, evaluated every 15 min**. Off-peak volume is only ~5 events per 15 min per lab concept, so the floors must be reached over an hour, not a single window.
 
| Detector | Raise when (60-min sliding window unless stated) |
|---|---|
| exec_errors (rule) | (errors+skips)/evals: binomial p<1e-6 and ≥5; any `error` in a high-crit rule (immediate) |
| unmapped (feed) | rate: binomial p<1e-6 and ≥10 unmapped (scope `feed`) |
| mapping_regression (valueset) | a code that belonged to value set V in any version active in the last 7 days arrives unmapped. Raised on the first occurrence, so it works on low-volume pharmacy. **Scope `valueset:V`**, not the feed |
| novel_code (feed) | code unseen in warm-up with ≥10 events (evidence) |
| null (concept) | binomial p<1e-6 and ≥10 |
| unit (concept) | ≥5 events with unit ∉ allowed |
| plausibility (concept) | >5% out of range and ≥5 |
| lag (feed, 15 min) | p95 > max(warm-up p99 + 30, 60) min, 2 windows in a row |
| feed_silence (feed, checked every 15 min) | no event for g ≥ 30 min, and a gap that long is very unlikely: s = −log10(exp(−λ·g)) above threshold, λ = warm-up event rate for that feed and hour-of-week. Quiet feeds (night lab, pharmacy) therefore wait longer than busy ones instead of raising false alarms |
| volume (concept, 60 min) | tail + CUSUM as above. **Volume source:** for concept-triggered rules this is the trigger concept; for event-triggered rules (AMIOTSH: `chart_open`) it is the count of trigger events. Historical-only concepts (TSH) have no volume series. |
| feed_volume (feed) | volume-down signals on ≥ 3 concepts of the same feed within 6 h → one feed-scoped signal (the feed-wide pattern of partial ingestion) |
| distribution (concept, rolling 6 h) | PSI > 0.25 with ≥50 values |
 
**Persistent signals.** Event-type signals stay **active** until their condition clears, so incidents can't auto-resolve while a fault persists:
- `config_guardrail` / `config_canary_diff` stay active while the rule or value set is on a non-known-good version. They clear only on restore to a known-good version.
- `mapping_regression` stays active until the value set gets a new version (a fix or a restore). If the code still arrives unmapped after that, it is raised again.
**Config detectors (on version change):** compare against the **last known-good version** (the most recent version that raised no config signal), not simply the previous one.
- **Restore:** if the new version's content hash equals any earlier known-good version, it is a restore. No signal is raised; record a `config_change` of kind `restore`. This is why clearing the 6.0→60 fault doesn't trigger a new alert.
- `config_guardrail`: a threshold outside the concept's plausible range, or outside 0.5–2× of the known-good value.
- `config_canary_diff`: re-run the raw 7-day buffer through normalizer + rules with known-good vs new config in a throwaway state store. Raise if known-good ≥ 5 firings and new/known-good ∉ [0.5, 2].
**Severity per detector** (H/M/L = the scope's severity tier, §6; no downstream rules = L):
 
| Detector | Severity |
|---|---|
| feed_silence | SEV1 |
| exec_errors, unit, config_guardrail, config_canary_diff | H → SEV1, M/L → SEV2 |
| unmapped, null, mapping_regression | H → SEV1, M/L → SEV2 |
| feed_volume | SEV2 |
| plausibility, lag | SEV2 |
| volume | down → SEV2, up → SEV3 |
| tail_down, cusum_down, silence | H → SEV1, M → SEV2, L → SEV3 |
| tail_up, cusum_up, ratio | SEV2; SEV1 if H and x ≥ 5λ0 |
| novel_code, distribution | SEV3 |
 
- **Opening incidents:** an incident opens only on a signal of SEV2 or higher. SEV3 signals only attach to existing incidents as evidence.
- **Single healthy target used everywhere:** zero SEV1/SEV2 signals, which means zero incidents of any kind. Under a census surge, SEV2 output signals are expected but must become notices.
**Thresholds.** Every statistic is on a "higher = more anomalous" scale: p-value detectors use `s = −log10(p)`, so α=1e-4 becomes s=4.
- Defaults:
  | Detector | Default threshold |
  |---|---|
  | tail | s 4 |
  | silence | s 3 |
  | unmapped, null, exec | s 6 |
  | CUSUM up/down | h = 6.5 |
  | ratio CUSUM | h = 8.5 |
  | PSI | 0.25 |
  | feed_silence | s 6 |
- `make calibrate` runs seeds 1–20 × 14 healthy days and records each run's maximum statistic per detector × scope.
- New threshold = `max(default, calibrated, gumbel)`, where calibrated = `max_obs + 1.0` for −log10 p statistics (10× stricter), or `1.2 × max_obs` for CUSUM and PSI, and gumbel is the 1 − 10⁻⁴ quantile of a Gumbel fit to the per-run maxima (docs/DECISIONS.md).
- Count floors, the 30-min silence floor, lag and config rules are deterministic and not calibrated.
- Output goes to `config/calibration.json` (committed).
**Population change vs malfunction.** A rule's output signal becomes a `population_shift_notice` (not a malfunction) when all of these hold:
1. No exec, contract (**excluding `volume`, `feed_volume` and `distribution`**, which a real census change also moves), mapping or config signal on any lineage node of the rule in the **past 2 h**. There is no waiting. If such a signal arrives later while the notice is open, the notice is **converted** to a malfunction incident (same id, kind changes, `incident.updated`).
2. The ratio CUSUM is quiet.
3. Every live volume source of the rule (see `volume` above; historical-only concepts excluded) has an observed/expected ratio over the last 6 h on the same side as the rule's firing ratio, by at least 10% (≥ 1.10 when firing is up, ≤ 0.90 when down). For AMIOTSH the only source is `chart_open` volume, which rises in a surge.
## 8. Incidents
 
- **Lineage nodes:** `feed:lab → code:LOINC:2823-3 → valueset:potassium_serum → concept:potassium_serum → rule:HYPERK_001`.
- **Correlation** happens through shared **rules**, not shared feeds, so one lab incident doesn't swallow unrelated lab faults.
  - A new signal on node *n* joins an open incident (updated within 180 sim-min) if `downstream_rules(n) ∩ incident_rules ≠ ∅`, where `incident_rules` is the union of downstream rules of its signals' nodes.
  - **Feed-scoped `unmapped` and `novel_code` signals have no downstream rules until attributed** (their severity still uses the feed's tier). They are attributed to a concept of the same feed with a volume-down signal within 2 h; if several concepts dropped, the one whose missing volume is closest to the unmapped count. Once attributed they count as signals on that concept, for root and rules.
    - Volume drop first: the unmapped/novel signals join that concept's incident.
    - Unmapped first (the usual case, e.g. 10:45 vs the 11:00 bucket): they wait in their own incident (root = feed) that absorbs only other unattributed unmapped/novel signals of that feed. When the volume-down signal arrives, it joins this incident, which is re-rooted at the concept (`incident.updated`).
  - **Only feed-wide detectors (`feed_silence`, `lag`, `feed_volume`) make a feed-root incident absorbing:** while it is open, every signal from that feed's concepts and rules joins it. When it opens, open incidents of the last 2 h whose signals are all on that feed's nodes are **merged** into it: their signals move over, and the old incident is resolved with `merged_into` set.
  - **Root** = most upstream node among the incident's attributed signals: feed > valueset > concept > rule. Otherwise apply the §7 population-shift policy, then open a new incident.
  - Demo check: the glucose unit storm (rules {HYPOGLY}) does not share rules with the potassium incident ({HYPERK}), so it opens its own incident.
- **Affected vs at risk:** `affected_rules` are rules whose own monitors deviate; `at_risk_rules` are downstream of the root but not yet deviating.
- **Severity:** max hint, upgraded to SEV1 if a high-criticality rule is silenced or storming (≥5× expected).
- **Lifecycle:** open → acknowledged → resolved. **Auto-resolve on monitors only:** every attached detector has been normal for 120 sim-min. Normal means:
  - contracts within limits for 8 consecutive windows;
  - CUSUM below h/2;
  - silence cleared by a firing;
  - no **persistent** signal still active (config, mapping regression; §7).
  The incident manager never reads fault state; that's why §14's isolation scan can pass.
- **Rule status** (shown on Overview/Rules), first match wins:
  1. `MALFUNCTION`: rule in `affected_rules` of an open malfunction incident. (A rule whose signals became a population-shift notice is not a malfunction.)
  2. `AT_RISK`: rule in `at_risk_rules` of an open malfunction incident.
  3. `DEGRADED`: active SEV3 signal on its scope, or rule in an open population-shift notice.
  4. `HEALTHY`.
  - A signal is **active** until its detector is back to normal (the auto-resolve conditions below); persistent signals follow §7.
- **SQLite tables:** runs, rule_versions, valueset_versions, config_changes, fault_journal, signals, incidents, incident_signals, metric_buckets, eval_results.
## 9. Faults
 
Faults are in-process only, reversible (restore = new config version), at most one per type+target, and blocked during warm-up. Stage order: feed interruption → partial ingestion → code remap → missing field → unit mismatch → latency; then config faults; census surge acts in the generator. Each fault has its own RNG stream.
 
**Presets** (UI buttons; also the fault-matrix test cases). The matrix test injects every preset at a **fixed onset: live day 1, 10:00** (off-peak, so deadlines are not helped by the 05:00 draw). The first signal must arrive by the deadline; the root is checked at deadline + 60 min, after attribution has had time to happen.
 
| Type id | Preset (UI button) | Mechanism | Expected first signal | Expected root | Test deadline |
|---|---|---|---|---|---|
| CODE_REMAP | Remap potassium code | K events get `LOCAL:LAB:K2` | unmapped(lab) + novel_code | concept:potassium_serum | ≤ 75 min |
| MISSING_FIELD | Null creatinine values (80%) | value = null | null(Cr), exec_errors(AKI) | concept:creatinine_serum | ≤ 75 min |
| UNIT_MISMATCH | Glucose switches to mmol/L | value ÷ 18.016, unit mmol/L | unit(glucose) → HYPOGLY storm | concept:glucose_serum | ≤ 60 min |
| THRESHOLD_MUTATION | Threshold typo 6.0 → 60 | HYPERK version n+1 | config_guardrail + canary_diff | rule:HYPERK_001 | ≤ 15 min |
| FEED_INTERRUPTION | Lab interface down | drop lab events | feed_silence(lab); 6 rules at risk (AMIOTSH reads TSH history from the lab feed and may over-fire) | feed:lab | ≤ 75 min |
| LATENCY | Lab interface delayed 4 h | delay ramps 0→240 min over 60 min (a step would look like an outage) | lag(lab) | feed:lab | ≤ 120 min |
| TERMINOLOGY_DRIFT | Pharmacy update breaks amiodarone mapping | value set replaces 703 with typo 7030; feed unchanged | mapping regression (no novel code — distinguishes it from remap) or canary_diff | valueset:amiodarone | ≤ 24 h |
| PARTIAL_INGESTION | Lab drops 40% of messages | Bernoulli drop | volume CUSUM down → feed_volume | feed:lab | ≤ 12 h |
| CENSUS_SURGE | **Control:** flu surge +40% admissions | generator multiplier | population_shift_notice only | — | no malfunction in 72 h |
 
**Ranges for training and evaluation** (sampled uniformly from each fault's own RNG stream):
 
| Type id | Target | Magnitude |
|---|---|---|
| CODE_REMAP | one lab concept: K, Cr, glucose, Na, platelets, lactate | fraction 0.5–1.0; new code `LOCAL:LAB:<random>` |
| MISSING_FIELD | one of K, Cr, glucose, Na, platelets, hemoglobin, lactate (field `value`); never TSH, which is historical-only | fraction 0.3–1.0 |
| UNIT_MISMATCH | glucose (mg/dL→mmol/L, ÷18.016) or creatinine (mg/dL→µmol/L, ×88.4) | fraction 1.0 |
| THRESHOLD_MUTATION | one `value_compare` rule: HYPERK, HYPOGLY, LACT | factor ∈ {0.1, 10, 0.8, 1.25}. The subtle 0.8/1.25 edits pass the guardrail by design; they test canary_diff and the ratio detector. |
| FEED_INTERRUPTION | lab or pharmacy; whole feed or one emitted concept (50/50) | 100% drop |
| LATENCY | lab | delay 60–360 min, ramp 60 min |
| TERMINOLOGY_DRIFT | one **emitted** code: 2823-3, 6298-4, 2160-0, 2345-7, 2339-0, 2951-2, 777-3, 718-7, 2524-7, 32693-4, 703, 5224 (never TSH 3016-3) | replaced by itself plus one appended digit |
| PARTIAL_INGESTION | lab | drop 0.2–0.6 |
| CENSUS_SURGE | admissions | ×1.2–1.6 |
 
## 10. AI
 
**Triage classifier (MVP)**
- Labels: the 8 fault types + POPULATION_SHIFT.
- Features (~30, from detector outputs/metrics only): signal counts per detector, max statistic/threshold per layer, output direction, root-concept volume ratio, unmapped/null ratios vs baseline, novel-code count, unit violations, lag delta, max PSI, affected counts, root node type, config-change flag (rule/valueset), canary diff ratio, ratio-CUSUM flag.
- Snapshot at incident open + 60 sim-min. Live: run at open and on new signals, labeled "provisional" until +60.
- Training: `make train` runs seeds 1–40 with 9 episodes per seed, one per label (random target, magnitude and onset within live day 1, using §9 ranges). Output: `HistGradientBoostingClassifier` + isotonic calibration → `ai/model.joblib`, `model_card.md`.
- **Warm-up snapshots (cost):**
  - Each seed's 28-day warm-up runs **once**. The engine state (generator cursor, patient state, buffers, baselines, detector state) is pickled to `data/snapshots/seed-<n>.pkl`. Every episode and every eval twin run for that seed starts from a deep copy.
  - Episodes stop at the first matching incident + 60 min, or after 48 h.
  - Seeds run in parallel (`--jobs`, default = CPU count).
  - Rough cost: ~40 × 130k warm-up + ~360 × ≤ 10k episode events ≈ 9M events.
  - A determinism test checks that a run resumed from a snapshot equals a run straight through.
- Evaluate on seeds 101–120 against the **decision-table baseline** (ordered rules, e.g. rule config change → THRESHOLD_MUTATION, valueset change → TERMINOLOGY_DRIFT, unit violations → UNIT_MISMATCH, feed silence → FEED_INTERRUPTION, lag → LATENCY, nulls → MISSING_FIELD, novel code + unmapped → CODE_REMAP, uniform volume drop → PARTIAL_INGESTION, ratio quiet + volume up → POPULATION_SHIFT). The decision table is also the fallback if the model is missing.
- Output: `{method, probabilities, top_cause, top_features (global permutation importance, non-zero for this incident), model_version}`.
- README must state that the classifier learns our simulated fault signatures; real-world accuracy is unknown.
**Narratives**
- MVP: deterministic templates per fault type, filled only from evidence fields.
- Stretch: Groq (`openai/gpt-oss-120b` default; `temperature=0`, JSON mode, max 400 tokens), only when `CANARY_LLM_ENABLED=1` and `GROQ_API_KEY` is set.
- Input: incident, triage, evidence list with ids, `allowed_causes` (triage top 3), `allowed_checks` (fixed ids).
- Output: `{summary ≤60 words, probable_cause, evidence_ids, recommended_checks, uncertainty ≤30 words}`.
- Reject → template if any of:
  - the output fails schema validation;
  - the cause, checks or evidence ids are not in the allowed lists;
  - a number in the text doesn't appear in the input;
  - the text matches the denylist `administer|give|dose|prescribe|treat`;
  - a timeout (8 s) or HTTP 429.
- Call only on incident open or "Regenerate"; cache by incident + signal-set hash; never call in tests or eval.
- Inputs are passed as JSON data; the model has no tools; output is never executed. Label it "AI-generated — verify against evidence".
## 11. API
 
REST under `/api`. Errors: `{"error":{"code","message","details"}}` with 400 / 404 / 409 / 503.
 
| Endpoint | Notes |
|---|---|
| `GET /health` | status, replay_state |
| `GET /replay` · `POST /replay/{start,pause,resume,reset}` · `PUT /replay/speed` | start body `{scenario_id, seed}`; invalid transition → 409 |
| `GET /overview` | rule counts by status, open incidents by severity, event rate, active faults, last detection latency |
| `GET /rules` · `/rules/{id}` · `/rules/{id}/timeseries?window_hours=72` · `/rules/{id}/versions` | timeseries: fired, expected, band (Poisson 2.5–97.5%), eligible, errors, markers |
| `GET /concepts/{id}/timeseries` · `/feeds` · `/lineage` | |
| `GET /faults/catalog` · `/faults/active` · `POST /faults` · `DELETE /faults/{id}` · `POST /faults/clear-all` | POST returns FaultSpec starting at next 15-min boundary |
| `GET /incidents` · `/incidents/{id}` · `POST /incidents/{id}/{ack,resolve,explain}` | explain rate-limited 1/10 s |
| `GET /runs/{id}/journal` · `/eval/latest` | |
| `GET /metrics` (root) | Prometheus: firings, expected rate, concept volume, feed lag, open incidents, events processed |
 
**SSE `GET /api/stream`** (each payload includes `run_id`, `sim_min`):
- `replay.state` (with warm-up progress)
- `tick` (≤4/s)
- `bucket` (per 60 min: rule/concept/feed summaries)
- `signal`
- `incident.opened|updated|resolved`
- `fault.applied|cleared`
- `heartbeat` (every 15 s)
Client queues are bounded to 1,000 messages; slow clients are dropped.
 
## 12. Repo and phases
 
```
backend/canary/
  main.py settings.py models.py db.py bus.py engine.py
  sim/        rng.py hospital.py generator.py inspect.py params.yaml   # inspect.py = `python -m canary.sim.inspect`
  pipeline/   queue.py faults.py normalizer.py contracts.py
  terminology/registry.py
  rules/      schema.py loader.py conditions.py engine.py patient_state.py
  metrics/    buckets.py baselines.py prom.py
  detect/     base.py poisson.py ratio.py contracts.py config.py spc.py manager.py
  incidents/  lineage.py policy.py manager.py
  ai/         features.py rules_baseline.py classifier.py train.py narrator.py llm_narrator.py
  eval/       scenarios.yaml runner.py calibrate.py report.py
  api/        routes_*.py sse.py
  config/     valuesets.yaml feeds.yaml calibration.json rules/*.yaml
backend/tests/  golden/ unit/ detectors/ scenarios/ api/
frontend/src/   api/ stream/ components/ pages/
docs/           DECISIONS.md BASELINES.md DEMO_SCRIPT.md EVALUATION.md
Makefile docker-compose.yml Dockerfile README.md
```
 
Make targets: `dev test lint calibrate train eval eval-quick docker demo`. `eval-quick` = `python -m canary.eval.runner --seeds 101-103 --quick` (healthy + one episode per fault type, under 5 min).
 
| Phase (≈h) | Build | Done when |
|---|---|---|
| 1 Setup (3) | skeleton, deps, health endpoint, Docker, disclaimer banner, verify codes | `make dev`, `make test`, `docker compose up` all work |
| 2 Sim + rules (6) | generator, registry, normalizer, rule engine, 6 rules, `canary.sim.inspect` CLI | golden hash stable; 28 days < 15 s; all rules within targets on seeds 1–3; condition unit tests; no `eval`/`exec` in source |
| 3 Metrics + detectors (7) | buckets, baselines, §7 detectors, Prometheus, calibration | detector tests pass; seeds 201–203 × 14 healthy days → 0 SEV1/SEV2 signals (the single healthy target, §7); calibration committed |
| 4 Faults + incidents (6) | faults, config detectors, lineage, policy, incidents, replay loop, REST, SSE | fault matrix test (§9: first signal, root, deadline — no triage yet) passes on seed 201; no incident auto-resolves while its fault is active; surge → notice only; clear restores config; journal replay reproduces incidents |
| 5 Dashboard (7) | all pages, live charts, states | demo script runs in browser without reload; no console errors |
| 6 AI (4) | features, baseline, training (with snapshots), triage + templates in UI | training < 15 min with 4 jobs; held-out metrics printed; fault-matrix triage check passes (top cause = injected type; either code-related type accepted for CODE_REMAP/TERMINOLOGY_DRIFT); app works with model deleted |
| 7 Eval + polish (5) | runner, report, Evaluation page, README, video | `make eval` regenerates `docs/EVALUATION.md` from a clean clone |
 
Code freeze Fri Dec 4 12:00 ET; submit by 18:00 ET.
 
## 13. Dashboard
 
**Look:**
- Dark control room, status-only color, no gradients.
- Colors: bg `#0B0F14`, panel `#111821`, border `#1F2A37`, text `#E6EDF3`, muted `#8B98A5`; healthy `#3FB950`, at risk / degraded `#D29922`, malfunction `#F85149`, notice/expected `#58A6FF`, injected-fault markers `#A371F7`.
- Fonts: Inter for UI, JetBrains Mono for numbers, codes and ids.
- Status pills always show text plus color.
**Global chrome:**
- Left nav.
- Top bar with "SIMULATION — NOT FOR CLINICAL USE" badge, sim clock, play/pause/speed/reset and event rate.
- Warm-up overlay: "Learning normal behavior — day 17/28".
**Pages:**
- **Overview:**
  - KPI cards: rules, healthy, at risk/degraded, malfunction, open incidents, last detection latency.
  - Rule tiles: sparkline of fired vs expected band.
  - Feed strip: last event age, lag, unmapped %.
  - Top incidents and active fault chips.
- **Rules:** sortable table: status, fired 24 h vs expected, ratio, errors/skips, last fired.
- **Rule detail:**
  - 72 h chart: fired bars, expected line + band, purple fault marker, red incident marker, signal ticks.
  - Small charts: eligible, errors, upstream concept volume.
  - Detector state: CUSUM S vs h, silence p.
  - Lineage chain, YAML + version diff, related incidents.
- **Chaos:**
  - One card per preset: what it does, expected signals, Inject button (disabled in warm-up).
  - Active faults table with "detected after X min" and Clear / Clear all.
  - Live per-card timeline: scheduled → applied → first signal → incident.
- **Incident detail:**
  - Timeline, evidence cards (observed vs expected, statistic vs threshold, mini chart).
  - Triage bars (provisional label), narrative, blast radius.
  - Collapsed purple "ground truth" box, clearly separated.
- **Evaluation:** renders `/api/eval/latest`.
**Behavior:**
- Charts: max 336 points, no animation, update on `bucket` events only.
- Loading: skeletons. Empty: say what is monitored. Error: inline retry. SSE lost: grey dot, "Reconnecting…".
**Demo (90 s):**
1. Healthy overview.
2. Remap potassium during the day (08:00–22:00) → SEV1 incident within ~2 s wall at speed 30; open evidence + triage.
3. Rule chart shows the incident marker before firings visibly drop.
4. Glucose unit storm.
5. Evaluation page.
## 14. Evaluation and tests
 
**Scenarios (seeds 101–120):**
- Healthy runs of 14 live days.
- Each fault type: target and magnitude from §9 ranges, lasting 72 h. Onset on live day 2 at a random 15-min boundary. Time-to-detect is measured (not asserted), and results are also reported by onset period: peak (04:00–08:00), day (08:00–22:00), night.
- Surge ×1.2–1.6.
- Every fault run has a clean **twin run** (same seed, no fault).
**Metrics:**
 
| Metric | Definition |
|---|---|
| Detection rate | malfunction incident with matching lineage within 72 h (Wilson CI) |
| Time to detect | incident open − fault start (sim min): median, p90 |
| Missed alerts before detection | firings in the twin run but not the fault run between onset and detection |
| Spurious alerts before detection | the reverse (storm faults) |
| False incident rate | malfunction incidents per 100 rule-days on healthy runs; per run on surge |
| Triage | accuracy and macro-F1 vs decision table, confusion matrix |
| Throughput | headless events/s |
 
Comparators: SPC c-chart with 4 special-cause tests on daily counts; naive "no firing in 24 h". `docs/EVALUATION.md` lists environment, commands, seeds, tables and limitations (synthetic data, self-made faults, classifier trained on our simulator). No result numbers are written by hand.
 
**Tests (`make test`):**
- **Unit:** rng, registry versions, every condition type incl. null/edge/suppression, contracts, policy, narrator grounding/denylist.
- **Determinism:** golden hash; two full runs with journaled faults give identical signals and incidents; speed-independence.
- **Detectors:**
  - CUSUM: healthy ARL ≥ 2,000 h; 0.3× drop detected within 12 h in ≥95% of 200 trials.
  - Silence: alarm time ≈ −ln α / λ.
  - Tail: a 6× spike is caught in the same bucket.
  - Ratio: no alarm under census ×1.4 (≥99% of trials); 3× ratio detected within 6 h (≥95%).
  - PSI: mg/dL vs mmol/L > 0.25.
- **Fault matrix:** §9 table on seed 201 — expected first detector, expected root, deadline, restore, and auto-resolve only after the fault is cleared (never while it is active). Triage-cause assertions are added in Phase 6.
- **False positives:** seeds 201–203 healthy → 0 SEV1/SEV2 signals and 0 incidents; surge → notice only. If they fail, recalibrate — don't hand-edit thresholds.
- **Ground-truth isolation:** an AST scan confirms `detect/`, `incidents/`, `ai/features|classifier|narrator` never import faults or touch `fault_tags`/`FaultSpec`.
- **API:** every endpoint happy path + one error; SSE delivers `replay.state` + `tick` within 2 s.
- **Frontend (Vitest):** SSE reducer, formatters.
## 15. Do not implement · pitfalls
 
**Do not:**
- Real EHR/HL7/FHIR or real patient data.
- Auth.
- Kafka, Redis, Postgres, k8s.
- Rule-authoring UI or expression language (`eval`/`exec`).
- Chatbot.
- Any clinical advice.
- Mobile layouts, theme switcher.
- Grafana in the default compose profile.
**Pitfalls:**
 
| Pitfall | Fix |
|---|---|
| Nondeterminism | crc32 seeds, integer sim time |
| Blocking the event loop | Warm-up/backtests in a thread; bounded live ticks |
| SSE flooding | Throttle, send summaries |
| Chart lag | Memoize, no animation |
| Baselines learned from faults | No faults in warm-up; baselines never refit live |
| Hour-of-week false alarms | Seasonal λ0 |
| Low-volume rules never detected by outputs | Expected; input/config layers cover them |
| SQLite locks | Single writer, WAL |
| Swallowed detector errors | Log + show `DETECTOR_FAILURE` on overview |
| Overfitting thresholds | Fixed seed ranges (§4) |
 
**Safety:**
- Synthetic ids only.
- Secrets via `.env` (gitignored) and never sent to the frontend.
- Pydantic bounds on all inputs; `yaml.safe_load`.
- Bind to 127.0.0.1 by default.
- If eICU is used, commit only aggregate parameters and cite it.
## 16. Environment
 
| Var | Default |
|---|---|
| `CANARY_HOST` / `CANARY_PORT` | 127.0.0.1 / 8000 |
| `CANARY_DB_PATH` | ./data/canary.db |
| `CANARY_DEFAULT_SEED` / `CANARY_WARMUP_DAYS` | 42 / 28 |
| `CANARY_LLM_ENABLED` | 0 |
| `CANARY_LLM_BASE_URL` | https://api.groq.com/openai/v1 |
| `CANARY_LLM_MODEL` | openai/gpt-oss-120b |
| `GROQ_API_KEY` | — (free key from console.groq.com) |
 
**README must have:**
- Disclaimer, quickstart and the architecture diagram.
- Evaluation table copied from `docs/EVALUATION.md`, plus the command that produced it.
- Limitations, who benefits / who could be harmed, and next month's roadmap.
- An AI-tool disclosure line and data/library attribution.
 