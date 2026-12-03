import { useQueryClient } from "@tanstack/react-query";
import { useEffect } from "react";
import { create } from "zustand";
import type { ReplayInfo, StreamEvent } from "@/api/types";

export interface StreamState {
  connected: boolean;
  replay: ReplayInfo | null;
  simMin: number | null;
  events: number;
  rate: number; // events per wall second, smoothed
  lastTickAt: number | null; // wall ms
}

export const initial: StreamState = {
  connected: false,
  replay: null,
  simMin: null,
  events: 0,
  rate: 0,
  lastTickAt: null,
};

type Data = Record<string, unknown> & { sim_min?: number | null };

/** Pure SSE reducer: (state, event, payload, wall ms) → state. */
export function reduce(
  s: StreamState,
  event: StreamEvent | "open" | "error",
  data: Data,
  now: number,
): StreamState {
  switch (event) {
    case "open":
      return { ...s, connected: true };
    case "error":
      return { ...s, connected: false };
    case "replay.state": {
      const replay = data as unknown as ReplayInfo;
      const reset = replay.state === "IDLE" || replay.state === "WARMING_UP";
      return {
        ...s,
        replay,
        simMin: replay.sim_min,
        ...(reset ? { events: 0, rate: 0, lastTickAt: null } : {}),
      };
    }
    case "tick": {
      const events = Number(data.events ?? s.events);
      const dt = s.lastTickAt == null ? 0 : (now - s.lastTickAt) / 1000;
      const instant = dt > 0 ? Math.max(0, events - s.events) / dt : s.rate;
      return {
        ...s,
        events,
        simMin: data.sim_min ?? s.simMin,
        lastTickAt: now,
        rate: s.rate * 0.8 + instant * 0.2,
      };
    }
    default:
      return data.sim_min == null ? s : { ...s, simMin: data.sim_min };
  }
}

export const useStream = create<StreamState>(() => initial);

// Which cached REST data each event makes stale. Charts and tables refresh on `bucket` only (§13).
const STALE: Partial<Record<StreamEvent, string[][]>> = {
  bucket: [["overview"], ["rules"], ["rule"], ["series"], ["feeds"]],
  "incident.opened": [
    ["incidents"],
    ["incident"],
    ["overview"],
    ["rules"],
    ["faults"],
  ],
  "incident.updated": [["incidents"], ["incident"], ["overview"], ["rules"]],
  "incident.resolved": [["incidents"], ["incident"], ["overview"], ["rules"]],
  "fault.applied": [["faults"], ["overview"]],
  "fault.cleared": [["faults"], ["overview"]],
  signal: [["faults"]],
};
const EVENTS: StreamEvent[] = [
  "replay.state",
  "tick",
  "bucket",
  "signal",
  "incident.opened",
  "incident.updated",
  "incident.resolved",
  "fault.applied",
  "fault.cleared",
  "heartbeat",
];

/** One EventSource for the app; it reconnects by itself and the dot goes grey meanwhile. */
export function useStreamConnection() {
  const qc = useQueryClient();
  useEffect(() => {
    const es = new EventSource("/api/stream");
    const dispatch = (event: StreamEvent | "open" | "error", data: Data) =>
      useStream.setState((s) => reduce(s, event, data, Date.now()));
    es.onopen = () => dispatch("open", {});
    es.onerror = () => dispatch("error", {});
    for (const event of EVENTS)
      es.addEventListener(event, (e) => {
        const data = JSON.parse((e as MessageEvent<string>).data) as Data;
        const before = useStream.getState().replay?.state;
        dispatch(event, data);
        if (
          event === "replay.state" &&
          before !== (data as unknown as ReplayInfo).state
        )
          qc.invalidateQueries();
        for (const queryKey of STALE[event] ?? [])
          qc.invalidateQueries({ queryKey });
      });
    return () => es.close();
  }, [qc]);
}
