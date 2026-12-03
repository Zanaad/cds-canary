import { ChevronRight } from "lucide-react";
import { Link, useParams } from "react-router-dom";
import {
  useConceptSeries,
  useRule,
  useRuleSeries,
  useRuleVersions,
} from "@/api/client";
import type { DetectorName, RuleVersion } from "@/api/types";
import { MiniBars, ObservedChart, type SeriesPoint } from "@/components/charts";
import { QueryState } from "@/components/QueryState";
import { Mono, RulePill } from "@/components/status";
import { Badge } from "@/components/ui/badge";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { num, simClock, toYaml } from "@/lib/format";
import { cn } from "@/lib/utils";

const DETECTORS: [DetectorName, string][] = [
  ["cusum_up", "CUSUM up (S vs h)"],
  ["cusum_down", "CUSUM down (S vs h)"],
  ["ratio_up", "Firing ratio up"],
  ["ratio_down", "Firing ratio down"],
  ["silence", "Silence (−log10 p vs threshold)"],
];

export function RuleDetail() {
  const { id = "" } = useParams();
  const rule = useRule(id);
  const series = useRuleSeries(id, 72);
  const concept = useConceptSeries(rule.data?.trigger.concept ?? null, 72);
  return (
    <div className="flex flex-col gap-4">
      <QueryState query={rule} height="h-12">
        {(r) => (
          <div className="flex items-center gap-3">
            <h1 className="text-lg font-semibold">{r.name}</h1>
            <Mono>
              <span className="text-sm text-muted">
                {r.id} · v{r.version} · {r.criticality}
              </span>
            </Mono>
            <RulePill status={r.status} />
            {r.active_signals.map((s) => (
              <Badge key={s} variant="degraded">
                {s}
              </Badge>
            ))}
          </div>
        )}
      </QueryState>
      <Card>
        <CardHeader>
          <CardTitle>Firings, last 72 h</CardTitle>
          <CardDescription>
            Bars: fired per hour · dashed line and band: expected and its
            2.5–97.5% range · purple: injected fault · red: incident · dots:
            detector signals
          </CardDescription>
        </CardHeader>
        <CardContent>
          <QueryState
            query={series}
            height="h-64"
            empty="No complete hour yet."
            isEmpty={(s) => !s.points.length}
          >
            {(s) => (
              <ObservedChart
                points={s.points as unknown as SeriesPoint[]}
                observed="fired"
                label="fired"
                markers={s.markers}
              />
            )}
          </QueryState>
        </CardContent>
      </Card>
      <div className="grid grid-cols-3 gap-3">
        <Small title="Eligible evaluations">
          <QueryState query={series} height="h-24">
            {(s) => (
              <MiniBars
                points={s.points as unknown as SeriesPoint[]}
                field="eligible"
              />
            )}
          </QueryState>
        </Small>
        <Small title="Errors and skips">
          <QueryState query={series} height="h-24">
            {(s) => (
              <MiniBars
                points={s.points as unknown as SeriesPoint[]}
                field="errors"
                color="var(--color-malfunction)"
              />
            )}
          </QueryState>
        </Small>
        <Small
          title={`Upstream volume${rule.data?.trigger.concept ? ` · ${rule.data.trigger.concept}` : ""}`}
        >
          {rule.data && !rule.data.trigger.concept ? (
            <p className="text-sm text-muted">
              Event-triggered ({rule.data.trigger.event_kind}); its volume is
              the eligible series.
            </p>
          ) : (
            <QueryState query={concept} height="h-24">
              {(c) => (
                <MiniBars
                  points={c.points as unknown as SeriesPoint[]}
                  field="volume"
                  color="var(--color-notice)"
                />
              )}
            </QueryState>
          )}
        </Small>
      </div>
      <div className="grid grid-cols-2 gap-3">
        <Card>
          <CardHeader>
            <CardTitle>Detector state</CardTitle>
          </CardHeader>
          <CardContent className="flex flex-col gap-2">
            <QueryState query={rule}>
              {(r) =>
                DETECTORS.map(([key, label]) => {
                  const { S, h } = r.detectors[key];
                  const frac =
                    Number.isFinite(h) && h > 0 ? Math.min(1, S / h) : 0;
                  return (
                    <div key={key}>
                      <div className="flex justify-between text-xs">
                        <span className="text-muted">{label}</span>
                        <Mono>
                          {num(S, 2)} / {num(h, 2)}
                        </Mono>
                      </div>
                      <div className="h-1.5 rounded bg-border">
                        <div
                          className={cn(
                            "h-1.5 rounded",
                            frac >= 1
                              ? "bg-malfunction"
                              : frac >= 0.5
                                ? "bg-degraded"
                                : "bg-healthy",
                          )}
                          style={{ width: `${frac * 100}%` }}
                        />
                      </div>
                    </div>
                  );
                })
              }
            </QueryState>
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle>Lineage and incidents</CardTitle>
          </CardHeader>
          <CardContent className="flex flex-col gap-3">
            <QueryState query={rule}>
              {(r) => (
                <>
                  <div className="flex flex-wrap items-center gap-1 font-mono text-xs">
                    {r.lineage.map((n, i) => (
                      <span key={n} className="flex items-center gap-1">
                        {i > 0 && (
                          <ChevronRight className="size-3 text-muted" />
                        )}
                        <Badge>{n}</Badge>
                      </span>
                    ))}
                  </div>
                  <div className="flex flex-wrap gap-2 text-sm">
                    {r.incidents.length ? (
                      r.incidents.map((i) => (
                        <Link
                          key={i}
                          to={`/incidents/${i}`}
                          className="font-mono hover:underline"
                        >
                          {i}
                        </Link>
                      ))
                    ) : (
                      <span className="text-muted">No related incidents.</span>
                    )}
                  </div>
                </>
              )}
            </QueryState>
          </CardContent>
        </Card>
      </div>
      <Versions id={id} />
    </div>
  );
}

function Small({
  title,
  children,
}: {
  title: string;
  children: React.ReactNode;
}) {
  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-xs text-muted">{title}</CardTitle>
      </CardHeader>
      <CardContent>{children}</CardContent>
    </Card>
  );
}

const yaml = (v: RuleVersion) => toYaml(v.content).split("\n");

function Versions({ id }: { id: string }) {
  const versions = useRuleVersions(id);
  return (
    <Card>
      <CardHeader>
        <CardTitle>Definition and versions</CardTitle>
        <CardDescription>
          Read-only. Highlighted lines differ from the previous version.
        </CardDescription>
      </CardHeader>
      <CardContent>
        <QueryState query={versions}>
          {(vs) => {
            const cur = vs[vs.length - 1];
            const prev = new Set(
              vs.length > 1 ? yaml(vs[vs.length - 2]) : yaml(cur),
            );
            return (
              <div className="grid grid-cols-[1fr_16rem] gap-4">
                <pre className="overflow-auto rounded-md bg-bg p-3 font-mono text-xs">
                  {yaml(cur).map((line, i) => (
                    <div
                      key={i}
                      className={cn(
                        !prev.has(line) && "bg-degraded/20 text-degraded",
                      )}
                    >
                      {line}
                    </div>
                  ))}
                </pre>
                <ul className="flex flex-col gap-1 text-xs">
                  {[...vs].reverse().map((v) => (
                    <li key={v.version} className="flex justify-between gap-2">
                      <Mono>v{v.version}</Mono>
                      <span className="text-muted">{v.kind}</span>
                      <Mono>
                        {v.sim_min == null ? "warm-up" : simClock(v.sim_min)}
                      </Mono>
                    </li>
                  ))}
                </ul>
              </div>
            );
          }}
        </QueryState>
      </CardContent>
    </Card>
  );
}
