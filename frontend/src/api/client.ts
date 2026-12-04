import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type {
  CatalogEntry,
  Evaluation,
  ConceptSeries,
  FaultTimeline,
  Feed,
  Incident,
  IncidentDetail,
  Overview,
  ReplayInfo,
  RuleDetail,
  RuleRow,
  RuleSeries,
  RuleVersion,
} from "./types";

export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    message: string,
  ) {
    super(message);
  }
}

type Envelope = { error?: { code: string; message: string } } | null;

export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const r = await fetch(`/api${path}`, {
    ...init,
    headers: { "content-type": "application/json", ...init?.headers },
  });
  const body: unknown = await r.json().catch(() => null);
  if (!r.ok) {
    const e = (body as Envelope)?.error;
    throw new ApiError(
      r.status,
      e?.code ?? "ERROR",
      e?.message ?? r.statusText,
    );
  }
  return body as T;
}

const post = <T>(path: string, body?: unknown, method = "POST") =>
  api<T>(path, {
    method,
    body: body === undefined ? undefined : JSON.stringify(body),
  });

export const useOverview = () =>
  useQuery({
    queryKey: ["overview"],
    queryFn: () => api<Overview>("/overview"),
  });
export const useRules = () =>
  useQuery({ queryKey: ["rules"], queryFn: () => api<RuleRow[]>("/rules") });
export const useRule = (id: string) =>
  useQuery({
    queryKey: ["rule", id],
    queryFn: () => api<RuleDetail>(`/rules/${id}`),
  });
export const useRuleSeries = (id: string, hours: number) =>
  useQuery({
    queryKey: ["series", "rule", id, hours],
    queryFn: () =>
      api<RuleSeries>(`/rules/${id}/timeseries?window_hours=${hours}`),
  });
export const useRuleVersions = (id: string) =>
  useQuery({
    queryKey: ["rule", id, "versions"],
    queryFn: () => api<RuleVersion[]>(`/rules/${id}/versions`),
  });
export const useConceptSeries = (concept: string | null, hours: number) =>
  useQuery({
    queryKey: ["series", "concept", concept, hours],
    queryFn: () =>
      api<ConceptSeries>(
        `/concepts/${concept}/timeseries?window_hours=${hours}`,
      ),
    enabled: concept != null,
  });
export const useFeeds = () =>
  useQuery({ queryKey: ["feeds"], queryFn: () => api<Feed[]>("/feeds") });
export const useIncidents = (status: "open" | "all") =>
  useQuery({
    queryKey: ["incidents", status],
    queryFn: () => api<Incident[]>(`/incidents?status=${status}`),
  });
export const useIncident = (id: string) =>
  useQuery({
    queryKey: ["incident", id],
    queryFn: () => api<IncidentDetail>(`/incidents/${id}`),
  });
export const useCatalog = () =>
  useQuery({
    queryKey: ["catalog"],
    queryFn: () => api<CatalogEntry[]>("/faults/catalog"),
    staleTime: Infinity,
  });
export const useEvaluation = () =>
  useQuery({
    queryKey: ["evaluation"],
    queryFn: () => api<Evaluation>("/eval/latest"),
  });
export const useFaults = () =>
  useQuery({
    queryKey: ["faults"],
    queryFn: () => api<FaultTimeline[]>("/faults/active"),
  });

/** A POST/PUT/DELETE whose success refreshes the given queries. */
export function useAction<V>(
  fn: (v: V) => Promise<unknown>,
  invalidate: string[][],
) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: fn,
    onSuccess: () =>
      invalidate.forEach((queryKey) => qc.invalidateQueries({ queryKey })),
  });
}

export const actions = {
  start: (seed: number) => post<ReplayInfo>("/replay/start", { seed }),
  pause: () => post<ReplayInfo>("/replay/pause"),
  resume: () => post<ReplayInfo>("/replay/resume"),
  reset: () => post<ReplayInfo>("/replay/reset"),
  speed: (speed: number) => post<ReplayInfo>("/replay/speed", { speed }, "PUT"),
  inject: (type: string) => post<FaultTimeline>("/faults", { type }),
  clear: (id: string) =>
    post<FaultTimeline>(`/faults/${id}`, undefined, "DELETE"),
  clearAll: () => post<FaultTimeline[]>("/faults/clear-all"),
  ack: (id: string) => post<Incident>(`/incidents/${id}/ack`),
  resolve: (id: string) => post<Incident>(`/incidents/${id}/resolve`),
};
