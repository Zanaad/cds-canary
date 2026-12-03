import { useState } from "react";
import { Link } from "react-router-dom";
import { useIncidents } from "@/api/client";
import { QueryState } from "@/components/QueryState";
import { SeverityPill } from "@/components/status";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { label, simClock } from "@/lib/format";

export function Incidents() {
  const [status, setStatus] = useState<"open" | "all">("open");
  const incidents = useIncidents(status);
  return (
    <div className="flex flex-col gap-3">
      <div className="flex gap-2">
        {(["open", "all"] as const).map((s) => (
          <Button
            key={s}
            size="sm"
            variant={status === s ? "default" : "outline"}
            onClick={() => setStatus(s)}
          >
            {s === "open" ? "Open" : "All"}
          </Button>
        ))}
      </div>
      <Card>
        <QueryState
          query={incidents}
          empty="No incidents. Incidents open when a SEV1/SEV2 signal fires on a rule, concept, value set or feed."
          isEmpty={(r) => !r.length}
        >
          {(rows) => (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Severity</TableHead>
                  <TableHead>Incident</TableHead>
                  <TableHead>Root</TableHead>
                  <TableHead>Probable cause</TableHead>
                  <TableHead>Rules affected / at risk</TableHead>
                  <TableHead>Status</TableHead>
                  <TableHead>Opened</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {rows.map((i) => (
                  <TableRow key={i.incident_id}>
                    <TableCell>
                      <SeverityPill severity={i.severity} />
                    </TableCell>
                    <TableCell>
                      <Link
                        to={`/incidents/${i.incident_id}`}
                        className="hover:underline"
                      >
                        {i.title}
                      </Link>
                      <p className="font-mono text-xs text-muted">
                        {i.incident_id}
                        {i.kind === "population_shift_notice" &&
                          " · population shift"}
                        {i.merged_into && ` · merged into ${i.merged_into}`}
                      </p>
                    </TableCell>
                    <TableCell className="font-mono text-xs">
                      {i.root_node}
                    </TableCell>
                    <TableCell className="text-xs">
                      {i.triage ? label(i.triage.top_cause) : "—"}
                      {i.triage?.provisional && (
                        <span className="text-muted"> (provisional)</span>
                      )}
                    </TableCell>
                    <TableCell className="font-mono text-xs">
                      {i.affected_rules.length} / {i.at_risk_rules.length}
                    </TableCell>
                    <TableCell>
                      <Badge>{i.status}</Badge>
                    </TableCell>
                    <TableCell className="font-mono text-xs">
                      {simClock(i.opened_sim_min)}
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}
        </QueryState>
      </Card>
    </div>
  );
}
