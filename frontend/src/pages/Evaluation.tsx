import { useEvaluation } from "@/api/client";
import { QueryState } from "@/components/QueryState";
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

// Renders the last `make eval` run (docs/EVALUATION.md has the same tables).
export function Evaluation() {
  const evaluation = useEvaluation();
  return (
    <QueryState query={evaluation} height="h-64">
      {({ meta, tables }) => (
        <div className="flex flex-col gap-4">
          <div>
            <h1 className="text-lg font-semibold">Evaluation</h1>
            <p className="text-sm text-muted">
              Seeds {meta.seeds} (never used for tuning or training) ·{" "}
              {meta.healthy_days} healthy days and {meta.fault_hours} h per
              fault run · model {meta.model} · generated {meta.date} by{" "}
              <code>make eval</code>
            </p>
          </div>
          {tables.map((t) => (
            <Card key={t.title}>
              <CardHeader>
                <CardTitle>{t.title}</CardTitle>
                {t.note && <CardDescription>{t.note}</CardDescription>}
              </CardHeader>
              <CardContent>
                <Table>
                  <TableHeader>
                    <TableRow>
                      {t.columns.map((c) => (
                        <TableHead key={c}>{c}</TableHead>
                      ))}
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {t.rows.map((row, i) => (
                      <TableRow key={i}>
                        {row.map((x, j) => (
                          <TableCell
                            key={j}
                            className={j ? "font-mono text-xs" : "text-xs"}
                          >
                            {x}
                          </TableCell>
                        ))}
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              </CardContent>
            </Card>
          ))}
        </div>
      )}
    </QueryState>
  );
}
