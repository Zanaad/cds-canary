// REST and SSE shapes; change together with backend/canary/models.py and canary/api (code rule 10).
export type ReplayState = "IDLE" | "WARMING_UP" | "RUNNING" | "PAUSED";
export type Severity = "SEV1" | "SEV2" | "SEV3" | "NOTICE";
export type RuleStatus = "MALFUNCTION" | "AT_RISK" | "DEGRADED" | "HEALTHY";
export type DetectorName =
  "cusum_up" | "cusum_down" | "ratio_up" | "ratio_down" | "silence";

export interface ReplayInfo {
  state: ReplayState;
  run_id: number | null;
  seed: number | null;
  scenario_id: string | null;
  speed: number;
  warmup_progress: number;
  warmup_days: number;
  sim_min: number | null;
  error: string | null;
}

export interface FaultSpec {
  fault_id: string;
  type: string;
  params: Record<string, unknown>;
  start_sim_min: number;
  end_sim_min: number | null;
  source: "ui" | "scenario";
}

export interface FaultTimeline extends FaultSpec {
  status: "scheduled" | "active" | "cleared";
  first_signal_sim_min: number | null;
  incident_sim_min: number | null;
  detected_after_min: number | null;
}

export interface CatalogEntry {
  type: string;
  label: string;
  mechanism: string;
  expected: string;
  defaults: Record<string, unknown>;
}

export interface Overview {
  sim_min: number;
  rules_by_status: Partial<Record<RuleStatus, number>>;
  open_incidents_by_severity: Partial<Record<Severity, number>>;
  events_last_hour: number;
  events_total: number;
  active_faults: FaultSpec[];
  last_detection_latency: FaultTimeline | null;
  detector_failure: string | null;
}

export interface RuleRow {
  id: string;
  name: string;
  version: number;
  criticality: "high" | "medium" | "low";
  status: RuleStatus;
  fired_24h: number;
  expected_24h: number;
  ratio_24h: number | null;
  baseline_ratio: number;
  errors_24h: number;
  skipped_24h: number;
  last_fired_sim_min: number | null;
}

export interface RuleDetail {
  id: string;
  name: string;
  version: number;
  criticality: "high" | "medium" | "low";
  trigger: { event_kind: string; concept: string | null };
  conditions: Record<string, unknown>[];
  suppress: { per_patient_minutes: number } | null;
  status: RuleStatus;
  active_signals: string[];
  incidents: string[];
  detectors: Record<DetectorName, { S: number; h: number }>;
  lineage: string[];
}

export interface RulePoint {
  sim_min: number;
  fired: number;
  expected: number;
  band: [number, number];
  eligible: number;
  errors: number;
}

export interface Marker {
  sim_min: number;
  kind: "signal" | "config" | "incident" | "fault";
  label: string;
  severity?: Severity;
}

export interface RuleSeries {
  rule_id: string;
  points: RulePoint[];
  markers: Marker[];
}

export interface RuleVersion {
  version: number;
  hash: string;
  kind: "initial" | "change" | "restore";
  sim_min: number | null;
  content: Record<string, unknown>;
}

export interface ConceptPoint {
  sim_min: number;
  volume: number;
  expected: number;
  band: [number, number];
  nulls: number;
  unit_bad: number;
  implausible: number;
}

export interface ConceptSeries {
  concept: string;
  points: ConceptPoint[];
  active_signals: string[];
}

export interface Feed {
  feed: string;
  events_last_hour: number;
  unmapped_last_hour: number;
  lag_p95: number | null;
  last_ingest: number | null;
  active_signals: string[];
}

export interface Signal {
  signal_id: string;
  detector: string;
  scope_type: "rule" | "concept" | "feed" | "valueset";
  scope_id: string;
  sim_min: number;
  statistic: number;
  threshold: number;
  direction: "up" | "down" | "none";
  observed: number | null;
  expected: number | null;
  details: Record<string, unknown>;
  severity_hint: Severity;
}

export interface Triage {
  method: "model" | "decision_table";
  probabilities: Record<string, number>;
  top_cause: string;
  top_features: string[];
  model_version: string | null;
  provisional: boolean;
  sim_min: number;
}

export interface Narrative {
  method: "template";
  summary: string;
  probable_cause: string;
  evidence_ids: string[];
  recommended_checks: { id: string; text: string }[];
  uncertainty: string;
}

export interface Incident {
  incident_id: string;
  status: "open" | "acknowledged" | "resolved";
  kind: "malfunction" | "population_shift_notice";
  severity: Severity;
  title: string;
  root_node: string;
  affected_rules: string[];
  at_risk_rules: string[];
  affected_concepts: string[];
  affected_feeds: string[];
  opened_sim_min: number;
  updated_sim_min: number;
  resolved_sim_min: number | null;
  signal_ids: string[];
  triage: Triage | null;
  narrative: Narrative | null;
  merged_into: string | null;
}

export interface IncidentDetail extends Incident {
  signals: (Signal & { active: boolean })[];
  ground_truth: FaultTimeline[];
}

export interface EvalTable {
  title: string;
  note?: string;
  readme?: boolean;
  columns: string[];
  rows: (string | number)[][];
}

export interface Evaluation {
  meta: {
    date: string;
    seeds: string;
    healthy_days: number;
    fault_hours: number;
    model: string;
    python: string;
    sklearn: string;
    platform: string;
    cpus: number;
  };
  tables: EvalTable[];
}

export type StreamEvent =
  | "replay.state"
  | "tick"
  | "bucket"
  | "signal"
  | "incident.opened"
  | "incident.updated"
  | "incident.resolved"
  | "fault.applied"
  | "fault.cleared"
  | "heartbeat";
