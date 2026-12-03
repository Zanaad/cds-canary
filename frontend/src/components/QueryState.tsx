import type { UseQueryResult } from "@tanstack/react-query";
import { RotateCw } from "lucide-react";
import type { ReactNode } from "react";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";

/** Loading → skeleton, error → inline retry, empty → says what is monitored (§13). */
export function QueryState<T>({
  query,
  empty,
  isEmpty,
  height = "h-32",
  children,
}: {
  query: UseQueryResult<T>;
  empty?: string;
  isEmpty?: (data: T) => boolean;
  height?: string;
  children: (data: T) => ReactNode;
}) {
  if (query.isPending) return <Skeleton className={`w-full ${height}`} />;
  if (query.isError)
    return (
      <div className="flex items-center gap-3 rounded-md border border-malfunction/40 p-3 text-sm text-malfunction">
        {query.error.message}
        <Button size="sm" variant="outline" onClick={() => query.refetch()}>
          <RotateCw /> Retry
        </Button>
      </div>
    );
  if (empty && isEmpty?.(query.data))
    return <p className="p-3 text-sm text-muted">{empty}</p>;
  return <>{children(query.data)}</>;
}
