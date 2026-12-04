import {
  Activity,
  BarChart3,
  FlaskConical,
  LayoutDashboard,
  ListChecks,
  Pause,
  Play,
  RotateCcw,
  Siren,
} from "lucide-react";
import { useState } from "react";
import { NavLink, Outlet, useMatch } from "react-router-dom";
import { actions, useAction } from "@/api/client";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { cn } from "@/lib/utils";
import { simClock } from "@/lib/format";
import { useStream } from "@/stream/store";

const NAV = [
  { to: "/", label: "Overview", icon: LayoutDashboard },
  { to: "/rules", label: "Rules", icon: ListChecks },
  { to: "/incidents", label: "Incidents", icon: Siren },
  { to: "/chaos", label: "Chaos", icon: FlaskConical },
  { to: "/evaluation", label: "Evaluation", icon: BarChart3 },
];
const SPEEDS = [5, 15, 30, 60, 120, 360];

export function Layout() {
  const replay = useStream((s) => s.replay);
  const live = replay?.state === "RUNNING" || replay?.state === "PAUSED";
  const always = useMatch("/evaluation") != null; // stored results, no replay needed
  return (
    <div className="flex h-screen">
      <nav className="flex w-48 shrink-0 flex-col gap-1 border-r border-border bg-panel p-3">
        <div className="mb-4 flex items-center gap-2 px-2 font-semibold">
          <Activity className="size-4 text-healthy" /> CDS Canary
        </div>
        {NAV.map(({ to, label, icon: Icon }) => (
          <NavLink
            key={to}
            to={to}
            end={to === "/"}
            className={({ isActive }) =>
              cn(
                "flex items-center gap-2 rounded-md px-2 py-1.5 text-sm text-muted hover:bg-border/60",
                isActive && "bg-border text-text",
              )
            }
          >
            <Icon className="size-4" /> {label}
          </NavLink>
        ))}
      </nav>
      <div className="flex min-w-0 flex-1 flex-col">
        <TopBar />
        {replay?.error && (
          <div className="border-b border-malfunction/40 bg-malfunction/10 px-4 py-2 text-sm text-malfunction">
            {replay.error}
          </div>
        )}
        <main className="relative min-h-0 flex-1 overflow-auto p-4">
          {live || always ? (
            <Outlet />
          ) : replay?.state === "WARMING_UP" ? (
            <WarmUp />
          ) : (
            <StartPanel />
          )}
        </main>
      </div>
    </div>
  );
}

function TopBar() {
  const { replay, simMin, rate, connected } = useStream();
  const pause = useAction(actions.pause, []);
  const resume = useAction(actions.resume, []);
  const reset = useAction(actions.reset, []);
  const speed = useAction(actions.speed, []);
  const running = replay?.state === "RUNNING";
  const live = running || replay?.state === "PAUSED";
  return (
    <header className="flex h-12 shrink-0 items-center gap-3 border-b border-border bg-panel px-4">
      <span className="rounded border border-text px-2 py-0.5 font-mono text-xs font-semibold">
        SIMULATION — NOT FOR CLINICAL USE
      </span>
      <span className="font-mono text-sm">
        {simMin == null ? "—" : simClock(simMin)}
      </span>
      {live && (
        <>
          <Button
            size="icon"
            variant="outline"
            aria-label={running ? "Pause" : "Play"}
            onClick={() => (running ? pause : resume).mutate(undefined)}
          >
            {running ? <Pause /> : <Play />}
          </Button>
          <select
            aria-label="Speed"
            className="h-8 rounded-md border border-border bg-bg px-2 font-mono text-xs"
            value={replay?.speed}
            onChange={(e) => speed.mutate(Number(e.target.value))}
          >
            {SPEEDS.map((s) => (
              <option key={s} value={s}>
                {s} sim-min/s
              </option>
            ))}
          </select>
        </>
      )}
      {replay && replay.state !== "IDLE" && (
        <Button
          size="sm"
          variant="ghost"
          onClick={() => reset.mutate(undefined)}
        >
          <RotateCcw /> Reset
        </Button>
      )}
      <span className="ml-auto font-mono text-xs text-muted">
        {live ? `${Math.round(rate).toLocaleString()} events/s` : ""}
      </span>
      <span className="flex items-center gap-1.5 text-xs text-muted">
        <span
          className={cn(
            "size-2 rounded-full",
            connected ? "bg-healthy" : "bg-muted",
          )}
        />
        {connected ? "Live" : "Reconnecting…"}
      </span>
    </header>
  );
}

function WarmUp() {
  const replay = useStream((s) => s.replay);
  const days = replay?.warmup_days ?? 28;
  const progress = replay?.warmup_progress ?? 0;
  return (
    <div className="absolute inset-0 flex items-center justify-center bg-bg/80">
      <Card className="w-96 p-6">
        <p className="mb-1 font-semibold">
          Learning normal behavior — day {Math.round(progress * days)}/{days}
        </p>
        <p className="mb-4 text-sm text-muted">
          Baselines come from {days} healthy sim-days, replayed headless. Faults
          are blocked until this ends.
        </p>
        <div className="h-2 rounded bg-border">
          <div
            className="h-2 rounded bg-notice"
            style={{ width: `${progress * 100}%` }}
          />
        </div>
      </Card>
    </div>
  );
}

function StartPanel() {
  const [seed, setSeed] = useState(42);
  const start = useAction(actions.start, []);
  return (
    <div className="flex h-full items-center justify-center">
      <Card className="w-[28rem] p-6">
        <p className="mb-1 font-semibold">Start the synthetic hospital</p>
        <p className="mb-4 text-sm text-muted">
          A seeded hospital (lab, pharmacy and ADT feeds) replays through six
          alert rules. The monitors watch rule execution, data contracts, rule
          output and configuration.
        </p>
        <div className="flex items-center gap-2">
          <label className="text-sm text-muted" htmlFor="seed">
            Seed
          </label>
          <input
            id="seed"
            type="number"
            min={0}
            value={seed}
            onChange={(e) => setSeed(Number(e.target.value))}
            className="h-9 w-24 rounded-md border border-border bg-bg px-2 font-mono text-sm"
          />
          <Button onClick={() => start.mutate(seed)} disabled={start.isPending}>
            <Play /> Start replay
          </Button>
        </div>
        {start.isError && (
          <p className="mt-3 text-sm text-malfunction">{start.error.message}</p>
        )}
      </Card>
    </div>
  );
}
