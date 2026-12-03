import { describe, expect, it } from "vitest";
import {
  axisTime,
  duration,
  label,
  hhmm,
  num,
  pct,
  simClock,
  toYaml,
} from "./format";

describe("formatters", () => {
  it("formats sim time from the Monday epoch", () => {
    expect(hhmm(0)).toBe("00:00");
    expect(hhmm(28 * 1440 + 615)).toBe("10:15");
    expect(simClock(28 * 1440 + 615)).toBe("Day 29 · Mon 10:15");
    expect(simClock(1440 * 5 + 60)).toBe("Day 6 · Sat 01:00");
    expect(hhmm(-30)).toBe("23:30"); // pre-epoch history
    expect([axisTime(1440), axisTime(1800)]).toEqual(["Tue", "06:00"]);
  });

  it("formats durations, percentages and numbers", () => {
    expect(duration(75)).toBe("75 min");
    expect(duration(125)).toBe("2 h 05 min");
    expect(duration(3 * 1440 + 240)).toBe("3 d 4 h");
    expect(pct(0.0423)).toBe("4.2%");
    expect(pct(null)).toBe("—");
    expect(num(Number.NaN)).toBe("—");
    expect(label("FEED_INTERRUPTION")).toBe("Feed interruption");
  });

  it("renders a rule as YAML", () => {
    const rule = {
      id: "HYPERK_001",
      conditions: [{ type: "value_compare", op: ">", value: 6 }],
      suppress: null,
    };
    expect(toYaml(rule)).toBe(
      'id: HYPERK_001\nconditions:\n  - type: value_compare\n    op: ">"\n    value: 6',
    );
  });
});
