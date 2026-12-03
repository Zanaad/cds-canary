// Sim time is integer minutes since 2026-01-05T00:00Z, a Monday (§4).
const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const pad = (n: number) => String(n).padStart(2, "0");

export function hhmm(simMin: number): string {
  const m = ((simMin % 1440) + 1440) % 1440;
  return `${pad(Math.floor(m / 60))}:${pad(m % 60)}`;
}

/** Midnights show the weekday, other ticks the time of day. */
export function axisTime(simMin: number): string {
  return simMin % 1440 === 0
    ? DAYS[((Math.floor(simMin / 1440) % 7) + 7) % 7]
    : hhmm(simMin);
}

export function simClock(simMin: number): string {
  const day = Math.floor(simMin / 1440);
  return `Day ${day + 1} · ${DAYS[((day % 7) + 7) % 7]} ${hhmm(simMin)}`;
}

export function duration(minutes: number): string {
  const m = Math.max(0, Math.round(minutes));
  if (m < 120) return `${m} min`;
  if (m < 2880) return `${Math.floor(m / 60)} h ${pad(m % 60)} min`;
  return `${Math.floor(m / 1440)} d ${Math.floor((m % 1440) / 60)} h`;
}

export function pct(x: number | null | undefined, digits = 1): string {
  return x == null || !Number.isFinite(x)
    ? "—"
    : `${(x * 100).toFixed(digits)}%`;
}

export function num(x: number | null | undefined, digits = 0): string {
  return x == null || !Number.isFinite(x) ? "—" : x.toFixed(digits);
}

/** FEED_INTERRUPTION → "Feed interruption" */
export function label(id: string): string {
  const s = id.toLowerCase().replaceAll("_", " ");
  return s.charAt(0).toUpperCase() + s.slice(1);
}

/** Minimal YAML for plain rule definitions (objects, arrays, scalars). */
export function toYaml(value: unknown, indent = 0): string {
  const sp = " ".repeat(indent);
  if (Array.isArray(value))
    return value
      .map((v) => {
        const body = toYaml(v, indent + 2).trimStart();
        return `${sp}- ${body}`;
      })
      .join("\n");
  if (value !== null && typeof value === "object")
    return Object.entries(value)
      .filter(([, v]) => v !== null)
      .map(([k, v]) =>
        v !== null && typeof v === "object"
          ? `${sp}${k}:\n${toYaml(v, indent + 2)}`
          : `${sp}${k}: ${scalar(v)}`,
      )
      .join("\n");
  return `${sp}${scalar(value)}`;
}

const scalar = (v: unknown) =>
  typeof v === "string" && !/^[\w./-]+$/.test(v)
    ? JSON.stringify(v)
    : String(v);
