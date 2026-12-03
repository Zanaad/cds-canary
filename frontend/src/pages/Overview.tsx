import { Link } from "react-router-dom";
import {
  useFeeds,
  useIncidents,
  useOverview,
  useRules,
  useRuleSeries,
} from "@/api/client";
import type { RuleRow } from "@/api/types";
import { Spark, type SeriesPoint } from "@/components/charts";
import { QueryState } from "@/components/QueryState";
import { Mono, RulePill, SeverityPill } from "@/components/status";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { duration, hhmm, num, pct } from "@/lib/format";
import { useStream } from "@/stream/store";

const SEV_ORDER = { SEV1: 0, SEV2: 1, SEV3: 2, NOTICE: 3 };

export function Overview() {
  const overview = useOverview();
  const rules = useRules();
  return (
    <div className="flex flex-col gap-4">
      <QueryState query={overview} height="h-20">
        {(o) => {
          const s = o.rules_by_status;
          const open = Object.values(o.open_incidents_by_severity).reduce(
            (a, b) => a + (b ?? 0),
            0,
          );
          const latency = o.last_detection_latency;
          return (
            <div className="grid grid-cols-6 gap-3">
              <Kpi
                label="Rules"
                value={Object.values(s).reduce((a, b) => a + (b ?? 0), 0)}
              />
              <Kpi
                label="Healthy"
                value={s.HEALTHY ?? 0}
                color="text-healthy"
              />
              <Kpi
                label="At risk / degraded"
                value={(s.AT_RISK ?? 0) + (s.DEGRADED ?? 0)}
                color="text-degraded"
              />
              <Kpi
                label="Malfunction"
                value={s.MALFUNCTION ?? 0}
                color="text-malfunction"
              />
              <Kpi
                label="Open incidents"
                value={open}
                color={open ? "text-malfunction" : undefined}
              />
              <Kpi
                label="Last detection latency"
                value={
                  latency?.detected_after_min == null
                    ? "—"
                    : duration(latency.detected_after_min)
                }
                hint={
                  latency
                    ? `${latency.type} ${latency.fault_id}`
                    : "no fault injected"
                }
              />
            </div>
          );
        }}
      </QueryState>
      <QueryState query={rules} height="h-40">
        {(rows) => (
          <div className="grid grid-cols-3 gap-3">
            {rows.map((r) => (
              <RuleTile key={r.id} rule={r} />
            ))}
          </div>
        )}
      </QueryState>
      <FeedStrip />
      <div className="grid grid-cols-2 gap-3">
        <TopIncidents />
        <Card>
          <CardHeader>
            <CardTitle>Active faults</CardTitle>
          </CardHeader>
          <CardContent>
            <QueryState
              query={overview}
              empty="No fault injected. Use Chaos to break something."
              isEmpty={(o) => !o.active_faults.length}
            >
              {(o) => (
                <div className="flex flex-wrap gap-2">
                  {o.active_faults.map((f) => (
                    <Badge key={f.fault_id} variant="fault">
                      <Mono>{f.fault_id}</Mono> {f.type} · since{" "}
                      {hhmm(f.start_sim_min)}
                    </Badge>
                  ))}
                </div>
              )}
            </QueryState>
          </CardContent>
        </Card>
      </div>
    </div>
  );
}

function Kpi({
  label,
  value,
  color,
  hint,
}: {
  label: string;
  value: number | string;
  color?: string;
  hint?: string;
}) {
  return (
    <Card className="p-4">
      <p className="text-xs text-muted">{label}</p>
      <p className={`mt-1 font-mono text-2xl ${color ?? ""}`}>{value}</p>
      {hint && <p className="mt-1 truncate text-xs text-muted">{hint}</p>}
    </Card>
  );
}

function RuleTile({ rule }: { rule: RuleRow }) {
  const series = useRuleSeries(rule.id, 24);
  return (
    <Link to={`/rules/${rule.id}`}>
      <Card className="p-4 hover:border-muted">
        <div className="flex items-center justify-between gap-2">
          <div className="min-w-0">
            <p className="truncate text-sm font-medium">{rule.name}</p>
            <p className="font-mono text-xs text-muted">{rule.id}</p>
          </div>
          <RulePill status={rule.status} />
        </div>
        <QueryState query={series} height="h-12">
          {(s) => (
            <Spark
              points={s.points as unknown as SeriesPoint[]}
              observed="fired"
            />
          )}
        </QueryState>
        <p className="font-mono text-xs text-muted">
          24 h: {rule.fired_24h} fired · {num(rule.expected_24h, 1)} expected
        </p>
      </Card>
    </Link>
  );
}

function FeedStrip() {
  const feeds = useFeeds();
  const now = useStream((s) => s.simMin) ?? 0;
  return (
    <QueryState query={feeds} height="h-16">
      {(rows) => (
        <div className="grid grid-cols-3 gap-3">
          {rows.map((f) => (
            <Card
              key={f.feed}
              className="flex items-center justify-between p-3 text-sm"
            >
              <span className="font-medium capitalize">{f.feed} feed</span>
              <span className="font-mono text-xs text-muted">
                last event{" "}
                {f.last_ingest == null
                  ? "—"
                  : `${duration(now - f.last_ingest)} ago`}{" "}
                · lag p95 {num(f.lag_p95)} min · unmapped{" "}
                {pct(
                  f.events_last_hour
                    ? f.unmapped_last_hour / f.events_last_hour
                    : null,
                )}
              </span>
              {f.active_signals.length > 0 && (
                <Badge variant="malfunction">
                  {f.active_signals.join(", ")}
                </Badge>
              )}
            </Card>
          ))}
        </div>
      )}
    </QueryState>
  );
}

function TopIncidents() {
  const incidents = useIncidents("open");
  return (
    <Card>
      <CardHeader>
        <CardTitle>Top incidents</CardTitle>
      </CardHeader>
      <CardContent>
        <QueryState
          query={incidents}
          empty="No open incidents. All rules, feeds and value sets look normal."
          isEmpty={(r) => !r.length}
        >
          {(rows) => (
            <div className="flex flex-col gap-2">
              {[...rows]
                .sort((a, b) => SEV_ORDER[a.severity] - SEV_ORDER[b.severity])
                .slice(0, 5)
                .map((i) => (
                  <Link
                    key={i.incident_id}
                    to={`/incidents/${i.incident_id}`}
                    className="flex items-center gap-2 text-sm hover:underline"
                  >
                    <SeverityPill severity={i.severity} />
                    <span className="truncate">{i.title}</span>
                    <span className="ml-auto font-mono text-xs text-muted">
                      {hhmm(i.opened_sim_min)}
                    </span>
                  </Link>
                ))}
            </div>
          )}
        </QueryState>
      </CardContent>
    </Card>
  );
}
