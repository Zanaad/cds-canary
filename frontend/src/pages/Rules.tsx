import { ArrowUpDown } from "lucide-react";
import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { useRules } from "@/api/client";
import type { RuleRow, RuleStatus } from "@/api/types";
import { QueryState } from "@/components/QueryState";
import { RulePill } from "@/components/status";
import { Card } from "@/components/ui/card";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { duration, num, pct } from "@/lib/format";
import { useStream } from "@/stream/store";

const RANK: Record<RuleStatus, number> = {
  MALFUNCTION: 0,
  AT_RISK: 1,
  DEGRADED: 2,
  HEALTHY: 3,
};
type Key =
  | "status"
  | "id"
  | "fired_24h"
  | "ratio_24h"
  | "errors_24h"
  | "last_fired_sim_min";
const value = (r: RuleRow, k: Key) =>
  k === "status"
    ? RANK[r.status]
    : k === "errors_24h"
      ? r.errors_24h + r.skipped_24h
      : (r[k] ?? -1);

export function Rules() {
  const rules = useRules();
  const now = useStream((s) => s.simMin) ?? 0;
  const [sort, setSort] = useState<[Key, 1 | -1]>(["status", 1]);
  const head = (k: Key, label: string) => (
    <TableHead>
      <button
        className="inline-flex items-center gap-1"
        onClick={() => setSort(([s, d]) => [k, s === k ? (-d as 1 | -1) : 1])}
      >
        {label} <ArrowUpDown className="size-3" />
      </button>
    </TableHead>
  );
  return (
    <Card>
      <QueryState query={rules}>
        {(rows) => (
          <SortedTable rows={rows} sort={sort}>
            {(sorted) => (
              <Table>
                <TableHeader>
                  <TableRow>
                    {head("id", "Rule")}
                    {head("status", "Status")}
                    {head("fired_24h", "Fired 24 h vs expected")}
                    {head("ratio_24h", "Firing ratio vs baseline")}
                    {head("errors_24h", "Errors / skips 24 h")}
                    {head("last_fired_sim_min", "Last fired")}
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {sorted.map((r) => (
                    <TableRow key={r.id}>
                      <TableCell>
                        <Link to={`/rules/${r.id}`} className="hover:underline">
                          {r.name}
                        </Link>
                        <p className="font-mono text-xs text-muted">
                          {r.id} · v{r.version} · {r.criticality}
                        </p>
                      </TableCell>
                      <TableCell>
                        <RulePill status={r.status} />
                      </TableCell>
                      <TableCell className="font-mono">
                        {r.fired_24h} / {num(r.expected_24h, 1)}
                      </TableCell>
                      <TableCell className="font-mono">
                        {pct(r.ratio_24h)} / {pct(r.baseline_ratio)}
                      </TableCell>
                      <TableCell className="font-mono">
                        {r.errors_24h} / {r.skipped_24h}
                      </TableCell>
                      <TableCell className="font-mono text-muted">
                        {r.last_fired_sim_min == null
                          ? "—"
                          : `${duration(now - r.last_fired_sim_min)} ago`}
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            )}
          </SortedTable>
        )}
      </QueryState>
    </Card>
  );
}

function SortedTable({
  rows,
  sort,
  children,
}: {
  rows: RuleRow[];
  sort: [Key, 1 | -1];
  children: (r: RuleRow[]) => React.ReactNode;
}) {
  const sorted = useMemo(
    () =>
      [...rows].sort((a, b) =>
        value(a, sort[0]) > value(b, sort[0]) ? sort[1] : -sort[1],
      ),
    [rows, sort],
  );
  return <>{children(sorted)}</>;
}
