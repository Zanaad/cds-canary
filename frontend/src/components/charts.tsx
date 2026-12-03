import { memo } from "react";
import {
  Area,
  Bar,
  CartesianGrid,
  ComposedChart,
  Line,
  ReferenceDot,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import type { Marker } from "@/api/types";
import { SEVERITY_COLOR } from "@/components/status";
import { axisTime, simClock } from "@/lib/format";

// Charts: ≤ 336 points, no animation, data refreshed on `bucket` events only (§13).
const AXIS = { stroke: "var(--color-muted)", fontSize: 11, tickLine: false };
// Ticks on whole 2/6/12 h boundaries, so labels line up with the clock.
function timeAxis(points: { sim_min: number }[]) {
  const lo = points[0]?.sim_min ?? 0;
  const hi = points[points.length - 1]?.sim_min ?? 0;
  const step = hi - lo > 2160 ? 720 : hi - lo > 720 ? 360 : 120;
  const ticks: number[] = [];
  for (let t = Math.ceil(lo / step) * step; t <= hi; t += step) ticks.push(t);
  return {
    dataKey: "sim_min",
    type: "number" as const,
    domain: ["dataMin", "dataMax"],
    ticks,
    tickFormatter: axisTime,
  };
}
// Marker labels sit in different corners so markers at the same minute stay readable.
const MARK = {
  fault: ["var(--color-fault)", "insideTopLeft"],
  incident: ["var(--color-malfunction)", "insideTopRight"],
  config: ["var(--color-muted)", "insideBottomLeft"],
} as const;
const TOOLTIP = {
  contentStyle: {
    background: "var(--color-panel)",
    border: "1px solid var(--color-border)",
    fontSize: 12,
  },
  labelFormatter: (v: unknown) => simClock(Number(v)),
};

export interface SeriesPoint {
  sim_min: number;
  band: [number, number];
  expected: number;
  [key: string]: number | [number, number];
}

/** Observed bars against the expected line and its 2.5–97.5% band, with event markers. */
export const ObservedChart = memo(function ObservedChart({
  points,
  observed,
  label,
  markers = [],
  height = 260,
}: {
  points: SeriesPoint[];
  observed: string;
  label: string;
  markers?: Marker[];
  height?: number;
}) {
  const lo = points[0]?.sim_min ?? 0;
  const shown = markers.filter((m) => m.sim_min >= lo);
  return (
    <ResponsiveContainer width="100%" height={height}>
      <ComposedChart
        data={points}
        margin={{ top: 8, right: 8, bottom: 0, left: -16 }}
      >
        <CartesianGrid stroke="var(--color-border)" vertical={false} />
        <XAxis {...timeAxis(points)} {...AXIS} />
        <YAxis allowDecimals={false} {...AXIS} />
        <Tooltip {...TOOLTIP} />
        <Area
          dataKey="band"
          name="expected band"
          stroke="none"
          fill="var(--color-notice)"
          fillOpacity={0.12}
          isAnimationActive={false}
        />
        <Bar
          dataKey={observed}
          name={label}
          fill="var(--color-text)"
          fillOpacity={0.7}
          isAnimationActive={false}
        />
        <Line
          dataKey="expected"
          name="expected"
          stroke="var(--color-notice)"
          strokeDasharray="4 3"
          dot={false}
          isAnimationActive={false}
        />
        {shown.map((m, i) =>
          m.kind === "signal" ? (
            <ReferenceDot
              key={i}
              x={m.sim_min}
              y={0}
              r={3}
              fill={SEVERITY_COLOR[m.severity ?? "SEV3"]}
              stroke="none"
            />
          ) : (
            <ReferenceLine
              key={i}
              x={m.sim_min}
              stroke={MARK[m.kind][0]}
              strokeDasharray={m.kind === "config" ? "2 2" : undefined}
              label={{
                value: m.label,
                position: MARK[m.kind][1],
                fill: MARK[m.kind][0],
                fontSize: 10,
              }}
            />
          ),
        )}
      </ComposedChart>
    </ResponsiveContainer>
  );
});

/** Overview tile: observed line inside the expected band, no axes. */
export const Spark = memo(function Spark({
  points,
  observed,
}: {
  points: SeriesPoint[];
  observed: string;
}) {
  return (
    <ResponsiveContainer width="100%" height={48}>
      <ComposedChart
        data={points}
        margin={{ top: 2, right: 0, bottom: 2, left: 0 }}
      >
        <XAxis
          dataKey="sim_min"
          type="number"
          domain={["dataMin", "dataMax"]}
          hide
        />
        <YAxis hide />
        <Area
          dataKey="band"
          stroke="none"
          fill="var(--color-notice)"
          fillOpacity={0.15}
          isAnimationActive={false}
        />
        <Line
          dataKey={observed}
          stroke="var(--color-text)"
          dot={false}
          strokeWidth={1.5}
          isAnimationActive={false}
        />
      </ComposedChart>
    </ResponsiveContainer>
  );
});

/** Small single-series bars (eligible, errors, …). */
export const MiniBars = memo(function MiniBars({
  points,
  field,
  color = "var(--color-text)",
}: {
  points: SeriesPoint[];
  field: string;
  color?: string;
}) {
  return (
    <ResponsiveContainer width="100%" height={90}>
      <ComposedChart
        data={points}
        margin={{ top: 4, right: 4, bottom: 0, left: -24 }}
      >
        <XAxis {...timeAxis(points)} {...AXIS} />
        <YAxis allowDecimals={false} {...AXIS} />
        <Tooltip {...TOOLTIP} />
        <Bar
          dataKey={field}
          fill={color}
          fillOpacity={0.7}
          isAnimationActive={false}
        />
      </ComposedChart>
    </ResponsiveContainer>
  );
});
