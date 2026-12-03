import { describe, expect, it } from "vitest";
import { initial, reduce } from "./store";

const running = {
  state: "RUNNING",
  run_id: 1,
  seed: 42,
  scenario_id: "live",
  speed: 30,
  warmup_progress: 1,
  warmup_days: 28,
  sim_min: 40320,
  error: null,
};

describe("SSE reducer", () => {
  it("tracks connection", () => {
    expect(reduce(initial, "open", {}, 0).connected).toBe(true);
    expect(
      reduce({ ...initial, connected: true }, "error", {}, 0).connected,
    ).toBe(false);
  });

  it("takes replay state and sim time", () => {
    const s = reduce(initial, "replay.state", running, 0);
    expect(s.replay?.state).toBe("RUNNING");
    expect(s.simMin).toBe(40320);
  });

  it("derives a smoothed event rate from ticks", () => {
    let s = reduce(initial, "tick", { events: 100, sim_min: 40330 }, 1000);
    expect(s.rate).toBe(0);
    s = reduce(s, "tick", { events: 200, sim_min: 40340 }, 1250); // 100 events in 0.25 s = 400/s
    expect(s.rate).toBeCloseTo(80);
    expect(s.simMin).toBe(40340);
  });

  it("resets counters when a run resets", () => {
    const s = reduce(
      { ...initial, events: 500, rate: 9 },
      "replay.state",
      { ...running, state: "IDLE", sim_min: null },
      0,
    );
    expect([s.events, s.rate, s.simMin]).toEqual([0, 0, null]);
  });

  it("moves the clock on any timestamped event", () => {
    expect(reduce(initial, "bucket", { sim_min: 41000 }, 0).simMin).toBe(41000);
    expect(
      reduce({ ...initial, simMin: 5 }, "heartbeat", { sim_min: null }, 0)
        .simMin,
    ).toBe(5);
  });
});
