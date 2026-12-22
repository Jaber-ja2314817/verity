import { formatCost } from "./format";
import type { Totals, TraceEntry } from "../types";

export interface CostSplit {
  models: number | null; // null: price not known
  search: number | null;
  total: number | null;
  searchCounted: boolean; // false: still running, or stored before search costs were counted
}

/** What a check cost, in models and in search. Without final totals, the model calls so far. */
export function costSplit(trace: TraceEntry[], totals?: Totals): CostSplit {
  const priced = trace.filter((e) => e.cost_usd !== null);
  const unknown = trace.length > 0 && priced.length === 0; // no price is set for these models
  const summed = priced.reduce((sum, e) => sum + (e.cost_usd ?? 0), 0);
  if (totals?.search_cost_usd === undefined) {
    const models = unknown ? null : (totals?.cost_usd ?? summed);
    return { models, search: null, total: null, searchCounted: false };
  }
  const models = unknown ? null : (totals.model_cost_usd ?? null);
  const total = models === null || totals.search_cost_usd === null ? null : (totals.cost_usd ?? null);
  return { models, search: totals.search_cost_usd, total, searchCounted: true };
}

export function costSummary(c: CostSplit): string {
  if (!c.searchCounted) return `${formatCost(c.models)} (models only)`;
  return `${formatCost(c.total)} (models ${formatCost(c.models)}, search ${formatCost(c.search)})`;
}
