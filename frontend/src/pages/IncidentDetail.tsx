import { Check, CheckCheck } from "lucide-react";
import { Link, useParams } from "react-router-dom";
import {
  actions,
  useAction,
  useConceptSeries,
  useIncident,
  useRuleSeries,
} from "@/api/client";
import type { IncidentDetail as Detail, Signal } from "@/api/types";
import { MiniBars, type SeriesPoint } from "@/components/charts";
import { QueryState } from "@/components/QueryState";
import { Mono, SEVERITY_COLOR, SeverityPill } from "@/components/status";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { duration, label, num, simClock } from "@/lib/format";

export function IncidentDetail() {
  const { id = "" } = useParams();
  const incident = useIncident(id);
  const refresh = [["incident"], ["incidents"], ["overview"], ["rules"]];
  const ack = useAction(actions.ack, refresh);
  const resolve = useAction(actions.resolve, refresh);
  return (
    <QueryState query={incident} height="h-64">
      {(inc) => (
        <div className="flex flex-col gap-4">
          <div className="flex items-center gap-3">
            <SeverityPill severity={inc.severity} />
            <h1 className="text-lg font-semibold">{inc.title}</h1>
            <Badge>{inc.status}</Badge>
            {inc.kind === "population_shift_notice" && (
              <Badge variant="notice">population shift</Badge>
            )}
            {inc.merged_into && (
              <Link
                to={`/incidents/${inc.merged_into}`}
                className="text-sm text-muted hover:underline"
              >
                merged into {inc.merged_into}
              </Link>
            )}
            <div className="ml-auto flex gap-2">
              <Button
                size="sm"
                variant="outline"
                disabled={inc.status !== "open"}
                onClick={() => ack.mutate(inc.incident_id)}
              >
                <Check /> Acknowledge
              </Button>
              <Button
                size="sm"
                variant="outline"
                disabled={inc.status === "resolved"}
                onClick={() => resolve.mutate(inc.incident_id)}
              >
                <CheckCheck /> Resolve
              </Button>
            </div>
          </div>
          <div className="grid grid-cols-[1fr_20rem] gap-4">
            <div className="flex flex-col gap-3">
              <Timeline inc={inc} />
              <h2 className="text-sm font-semibold">Evidence</h2>
              <div className="grid grid-cols-2 gap-3">
                {inc.signals.map((s) => (
                  <Evidence key={s.signal_id} s={s} />
                ))}
              </div>
            </div>
            <div className="flex flex-col gap-3">
              <BlastRadius inc={inc} />
              <TriageCard inc={inc} />
              <NarrativeCard inc={inc} />
              <GroundTruth inc={inc} />
            </div>
          </div>
        </div>
      )}
    </QueryState>
  );
}

function Timeline({ inc }: { inc: Detail }) {
  const rows: [number, string, string?][] = [
    [inc.opened_sim_min, "opened"],
    ...inc.signals.map((s): [number, string, string] => [
      s.sim_min,
      `${s.detector} on ${s.scope_type}:${s.scope_id}`,
      SEVERITY_COLOR[s.severity_hint],
    ]),
  ];
  if (inc.resolved_sim_min != null)
    rows.push([
      inc.resolved_sim_min,
      inc.merged_into ? `merged into ${inc.merged_into}` : "resolved",
    ]);
  rows.sort((a, b) => a[0] - b[0]);
  return (
    <Card>
      <CardHeader>
        <CardTitle>Timeline</CardTitle>
      </CardHeader>
      <CardContent>
        <ol className="flex flex-col gap-1 text-sm">
          {rows.map(([t, text, color], i) => (
            <li key={i} className="flex items-center gap-3">
              <Mono>
                <span className="text-xs text-muted">{simClock(t)}</span>
              </Mono>
              <span
                className="size-2 rounded-full"
                style={{ background: color ?? "var(--color-muted)" }}
              />
              {text}
            </li>
          ))}
        </ol>
      </CardContent>
    </Card>
  );
}

function Evidence({ s }: { s: Signal & { active: boolean } }) {
  return (
    <Card>
      <CardHeader>
        <div className="flex items-center gap-2">
          <SeverityPill severity={s.severity_hint} />
          <CardTitle>{s.detector.replaceAll("_", " ")}</CardTitle>
          <Badge variant={s.active ? "malfunction" : "healthy"}>
            {s.active ? "active" : "normal"}
          </Badge>
        </div>
        <CardDescription className="font-mono">
          {s.scope_type}:{s.scope_id} · {simClock(s.sim_min)}
        </CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-2">
        <div className="grid grid-cols-2 gap-2 font-mono text-xs">
          <span className="text-muted">observed / expected</span>
          <span>
            {num(s.observed, 1)} / {num(s.expected, 1)}
          </span>
          <span className="text-muted">statistic / threshold</span>
          <span>
            {num(s.statistic, 2)} / {num(s.threshold, 2)}
          </span>
        </div>
        {s.scope_type === "rule" && <RuleMini id={s.scope_id} />}
        {s.scope_type === "concept" && <ConceptMini id={s.scope_id} />}
      </CardContent>
    </Card>
  );
}

const RuleMini = ({ id }: { id: string }) => {
  const q = useRuleSeries(id, 24);
  return (
    <QueryState query={q} height="h-20">
      {(s) => (
        <MiniBars points={s.points as unknown as SeriesPoint[]} field="fired" />
      )}
    </QueryState>
  );
};

const ConceptMini = ({ id }: { id: string }) => {
  const q = useConceptSeries(id, 24);
  return (
    <QueryState query={q} height="h-20">
      {(s) => (
        <MiniBars
          points={s.points as unknown as SeriesPoint[]}
          field="volume"
          color="var(--color-notice)"
        />
      )}
    </QueryState>
  );
};

function TriageCard({ inc }: { inc: Detail }) {
  const t = inc.triage;
  const probs = t
    ? Object.entries(t.probabilities)
        .filter(([, p]) => p > 0)
        .sort((a, b) => b[1] - a[1])
        .slice(0, 5)
    : [];
  return (
    <Card>
      <CardHeader>
        <div className="flex items-center gap-2">
          <CardTitle>Triage</CardTitle>
          {t && (
            <Badge variant={t.provisional ? "degraded" : "outline"}>
              {t.provisional ? "provisional" : "final"}
            </Badge>
          )}
        </div>
        {t && (
          <CardDescription>
            {t.method === "model"
              ? `Classifier ${t.model_version}`
              : "Decision table"}{" "}
            · {simClock(t.sim_min)}
          </CardDescription>
        )}
      </CardHeader>
      <CardContent className="flex flex-col gap-2 text-sm">
        {!t ? (
          <p className="text-muted">Triage runs when the incident opens.</p>
        ) : (
          <>
            {probs.map(([cause, p]) => (
              <div key={cause}>
                <div className="flex justify-between text-xs">
                  <span className={cause === t.top_cause ? "" : "text-muted"}>
                    {label(cause)}
                  </span>
                  <Mono>{p.toFixed(2)}</Mono>
                </div>
                <div className="h-1.5 rounded bg-border">
                  <div
                    className={
                      cause === t.top_cause
                        ? "h-1.5 rounded bg-notice"
                        : "h-1.5 rounded bg-muted"
                    }
                    style={{ width: `${p * 100}%` }}
                  />
                </div>
              </div>
            ))}
            <div className="flex flex-wrap gap-1 pt-1">
              {t.top_features.map((f) => (
                <Badge key={f} className="font-mono font-normal">
                  {f}
                </Badge>
              ))}
            </div>
          </>
        )}
      </CardContent>
    </Card>
  );
}

function NarrativeCard({ inc }: { inc: Detail }) {
  const n = inc.narrative;
  if (!n) return null;
  return (
    <Card>
      <CardHeader>
        <CardTitle>Summary</CardTitle>
        <CardDescription>
          Generated from the evidence by a template — verify against the
          evidence.
        </CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-3 text-sm">
        <p>{n.summary}</p>
        <div>
          <p className="text-xs text-muted">Recommended checks</p>
          <ul className="list-disc pl-4">
            {n.recommended_checks.map((c) => (
              <li key={c.id}>{c.text}</li>
            ))}
          </ul>
        </div>
        <p className="text-xs text-muted">{n.uncertainty}</p>
        <p className="font-mono text-xs text-muted">
          evidence: {n.evidence_ids.join(", ")}
        </p>
      </CardContent>
    </Card>
  );
}

function BlastRadius({ inc }: { inc: Detail }) {
  const rows: [string, string[], string][] = [
    ["Root", [inc.root_node], ""],
    ["Affected rules", inc.affected_rules, "/rules/"],
    ["At-risk rules", inc.at_risk_rules, "/rules/"],
    ["Concepts", inc.affected_concepts, ""],
    ["Feeds", inc.affected_feeds, ""],
  ];
  return (
    <Card>
      <CardHeader>
        <CardTitle>Blast radius</CardTitle>
      </CardHeader>
      <CardContent className="flex flex-col gap-2 text-sm">
        {rows.map(([label, items, link]) => (
          <div key={label}>
            <p className="text-xs text-muted">{label}</p>
            <div className="flex flex-wrap gap-1 font-mono text-xs">
              {items.length
                ? items.map((x) =>
                    link ? (
                      <Link key={x} to={link + x} className="hover:underline">
                        {x}
                      </Link>
                    ) : (
                      <span key={x}>{x}</span>
                    ),
                  )
                : "—"}
            </div>
          </div>
        ))}
      </CardContent>
    </Card>
  );
}

function GroundTruth({ inc }: { inc: Detail }) {
  return (
    <details className="rounded-lg border border-fault/40 bg-fault/5 p-4 text-sm">
      <summary className="cursor-pointer font-semibold text-fault">
        Ground truth (injected faults)
      </summary>
      <p className="mt-2 text-xs text-muted">
        Shown for evaluation only. Detectors and incidents never read it.
      </p>
      {inc.ground_truth.length ? (
        <ul className="mt-2 flex flex-col gap-1 font-mono text-xs">
          {inc.ground_truth.map((f) => (
            <li key={f.fault_id}>
              {f.fault_id} {f.type} from {simClock(f.start_sim_min)}
              {f.detected_after_min != null &&
                ` · detected after ${duration(f.detected_after_min)}`}
            </li>
          ))}
        </ul>
      ) : (
        <p className="mt-2 text-xs">
          No fault was active around this incident.
        </p>
      )}
    </details>
  );
}
