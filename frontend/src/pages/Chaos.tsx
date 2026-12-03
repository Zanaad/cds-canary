import { Zap } from "lucide-react";
import { actions, useAction, useCatalog, useFaults } from "@/api/client";
import type { FaultTimeline } from "@/api/types";
import { QueryState } from "@/components/QueryState";
import { Mono } from "@/components/status";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { duration, hhmm, simClock } from "@/lib/format";
import { useStream } from "@/stream/store";

const REFRESH = [["faults"], ["overview"]];

export function Chaos() {
  const catalog = useCatalog();
  const faults = useFaults();
  const inject = useAction(actions.inject, REFRESH);
  const clear = useAction(actions.clear, REFRESH);
  const clearAll = useAction(actions.clearAll, REFRESH);
  const warming = useStream((s) => s.replay?.state === "WARMING_UP");
  const latest = (type: string) => faults.data?.find((f) => f.type === type);
  const open = (faults.data ?? []).filter((f) => f.status !== "cleared");
  return (
    <div className="flex flex-col gap-4">
      {(inject.isError || clear.isError) && (
        <p className="text-sm text-malfunction">
          {(inject.error ?? clear.error)?.message}
        </p>
      )}
      <QueryState query={catalog} height="h-48">
        {(entries) => (
          <div className="grid grid-cols-3 gap-3">
            {entries.map((e) => {
              const f = latest(e.type);
              const active = f != null && f.status !== "cleared";
              return (
                <Card
                  key={e.type}
                  className={active ? "border-fault/60" : undefined}
                >
                  <CardHeader>
                    <CardTitle>{e.label}</CardTitle>
                    <CardDescription className="font-mono">
                      {e.type}
                    </CardDescription>
                  </CardHeader>
                  <CardContent className="flex flex-col gap-3 text-sm">
                    <p>{e.mechanism}</p>
                    <p className="text-xs text-muted">Expected: {e.expected}</p>
                    {f && <Steps f={f} />}
                    <Button
                      variant="fault"
                      size="sm"
                      disabled={warming || active || inject.isPending}
                      onClick={() => inject.mutate(e.type)}
                    >
                      <Zap /> Inject
                    </Button>
                  </CardContent>
                </Card>
              );
            })}
          </div>
        )}
      </QueryState>
      <Card>
        <CardHeader className="flex-row items-center justify-between">
          <CardTitle>Active faults</CardTitle>
          <Button
            size="sm"
            variant="outline"
            disabled={!open.length}
            onClick={() => clearAll.mutate(undefined)}
          >
            Clear all
          </Button>
        </CardHeader>
        <CardContent>
          <QueryState
            query={faults}
            empty="No active fault."
            isEmpty={() => !open.length}
          >
            {() => (
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>Fault</TableHead>
                    <TableHead>Status</TableHead>
                    <TableHead>Start</TableHead>
                    <TableHead>Detected after</TableHead>
                    <TableHead />
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {open.map((f) => (
                    <TableRow key={f.fault_id}>
                      <TableCell>
                        <Mono>{f.fault_id}</Mono> {f.type}
                      </TableCell>
                      <TableCell>
                        <Badge variant="fault">
                          {f.end_sim_min != null ? "clearing" : f.status}
                        </Badge>
                      </TableCell>
                      <TableCell className="font-mono text-xs">
                        {simClock(f.start_sim_min)}
                      </TableCell>
                      <TableCell className="font-mono">
                        {f.detected_after_min == null
                          ? "not yet"
                          : duration(f.detected_after_min)}
                      </TableCell>
                      <TableCell className="text-right">
                        <Button
                          size="sm"
                          variant="outline"
                          disabled={f.end_sim_min != null}
                          onClick={() => clear.mutate(f.fault_id)}
                        >
                          Clear
                        </Button>
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            )}
          </QueryState>
        </CardContent>
      </Card>
    </div>
  );
}

/** scheduled → applied → first signal → incident, for the latest fault of a preset. */
function Steps({ f }: { f: FaultTimeline }) {
  const steps: [string, number | null][] = [
    ["scheduled", f.start_sim_min],
    ["applied", f.status === "scheduled" ? null : f.start_sim_min],
    ["first signal", f.first_signal_sim_min],
    ["incident", f.incident_sim_min],
  ];
  return (
    <ol className="flex flex-col gap-0.5 font-mono text-xs">
      {steps.map(([label, t]) => (
        <li key={label} className={t == null ? "text-muted" : "text-fault"}>
          {t == null ? "○" : "●"} {label} {t != null && hhmm(t)}
          {label === "incident" &&
            f.detected_after_min != null &&
            ` (+${duration(f.detected_after_min)})`}
        </li>
      ))}
      {f.status === "cleared" && (
        <li className="text-muted">
          cleared {f.end_sim_min != null && hhmm(f.end_sim_min)}
        </li>
      )}
    </ol>
  );
}
