import { describe, expect, it } from "vitest";
import type { TraceEntry } from "../types";
import { costSplit, costSummary } from "./cost";

const call = (cost_usd: number | null): TraceEntry => ({
  step: "s", model: "m", input_tokens: 1, output_tokens: 1, latency_s: 1, cost_usd,
});

describe("costSplit", () => {
  it("keeps models and search apart", () => {
    const c = costSplit([call(0.002), call(0.002)], { model_cost_usd: 0.004, search_cost_usd: 0.048, cost_usd: 0.052 });
    expect(c).toEqual({ models: 0.004, search: 0.048, total: 0.052, searchCounted: true });
    expect(costSummary(c)).toBe("$0.052 (models $0.0040, search $0.048)");
  });
  it("says that older records and running checks cover the models only", () => {
    const old = costSplit([call(0.004)], { cost_usd: 0.004 });
    expect(old).toMatchObject({ models: 0.004, searchCounted: false });
    expect(costSummary(old)).toBe("$0.0040 (models only)");
    expect(costSummary(costSplit([call(0.001), call(0.002)]))).toBe("$0.0030 (models only)");
  });
  it("does not present an unknown price as free", () => {
    const unknown = costSplit([call(null)], { model_cost_usd: 0, search_cost_usd: 0.048, cost_usd: 0.048 });
    expect(unknown).toMatchObject({ models: null, search: 0.048, total: null });
    expect(costSplit([call(null)], { cost_usd: 0 }).models).toBeNull();
    expect(costSplit([call(0.1)], { model_cost_usd: 0.1, search_cost_usd: null, cost_usd: null }).total).toBeNull();
  });
  it("shows a fully reused check as free", () => {
    const c = costSplit([], { model_cost_usd: 0, search_cost_usd: 0, cost_usd: 0 });
    expect(costSummary(c)).toBe("$0 (models $0, search $0)");
  });
});
