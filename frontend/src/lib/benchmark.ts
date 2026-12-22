import type { Benchmark, Label } from "../types";

// eval/results/latest.json, written by scripts/bench/report.py. The first published result had
// only the core set, with "single" and "jury" at the top level and fewer numbers in each.
// Everything newer is optional here, and wrong types become undefined.

export const SETS = [
  { name: "core", title: "Core", about: "Plain facts, true or false" },
  { name: "hard", title: "Hard", about: "Myths, exact numbers, near misses" },
  { name: "tough", title: "Tough", about: "Missing context, cause and effect, open questions" },
] as const; // from easy to hard

export const LABELS: Label[] = ["TRUE", "FALSE", "MISLEADING", "UNVERIFIED"];

export interface Stages {
  search: { n: number; page: number; site: number };
  reading: { n: number; right_quote: number; quotes: number; dropped_quotes: number };
  judging: { n: number; exact: number };
  misses: { search: number; reading: number; judging: number };
}

/** The run that got the known evidence page instead of search results. */
export interface GoldRun {
  n: number;
  exact: number;
  with_search: number;
}

export interface ModeStats {
  n: number;
  errors?: number;
  exact?: number; // verdict is the label (missing in the first published result)
  correct?: number; // lenient: Misleading also counts for a claim labeled False
  abstain_rate?: number;
  avg_cost_usd?: number; // models and search together, or models only without the next two
  avg_model_cost_usd?: number;
  avg_search_cost_usd?: number;
  avg_time_s?: number;
  agreement_rate?: number;
  debate_rate?: number;
  byLabel?: Partial<Record<Label, number>>; // claims per label
  byKind?: Record<string, { n: number; exact: number }>;
  confusion?: Partial<Record<Label, Record<Label, number>>>; // label -> verdict -> claims
  stages?: Stages;
  gold?: GoldRun;
}

export interface Paired {
  n: number;
  single_only: number;
  jury_only: number;
  p_value: number;
}

export interface SetResult {
  name: string;
  single: ModeStats | null;
  jury: ModeStats | null;
  n: number;
  claimsTotal?: number;
  date?: string;
  models?: { fast?: string; judge?: string };
  labels?: { total: number; checked_by_two: number };
  paired?: Paired;
}

export interface BenchmarkSummary {
  headline: SetResult; // the hardest set with a result
  sets: SetResult[]; // from easy to hard
  rule?: string;
}

// ---------------------------------------------------------------- reading the file

type Obj = Record<string, unknown>;

function obj(v: unknown): Obj | undefined {
  return v && typeof v === "object" && !Array.isArray(v) ? (v as Obj) : undefined;
}

function num(v: unknown): number | undefined {
  return typeof v === "number" && Number.isFinite(v) ? v : undefined;
}

function str(v: unknown): string | undefined {
  return typeof v === "string" && v.trim() ? v.trim() : undefined;
}

/** These fields as numbers, or undefined if one is missing: a table needs all of them. */
function numbers<K extends string>(v: unknown, ...keys: K[]): Record<K, number> | undefined {
  const o = obj(v);
  if (!o || keys.some((k) => num(o[k]) === undefined)) return undefined;
  return Object.fromEntries(keys.map((k) => [k, o[k]])) as Record<K, number>;
}

function stages(v: unknown): Stages | undefined {
  const o = obj(v);
  const search = numbers(o?.search, "n", "page", "site");
  const reading = numbers(o?.reading, "n", "right_quote", "quotes", "dropped_quotes");
  const judging = numbers(o?.judging, "n", "exact");
  const misses = numbers(o?.misses, "search", "reading", "judging");
  return search && reading && judging && misses ? { search, reading, judging, misses } : undefined;
}

/** Applies `read` to every value of an object and leaves out what it cannot read. */
function mapped<T>(v: unknown, read: (x: unknown) => T | undefined): Record<string, T> | undefined {
  const entries = Object.entries(obj(v) ?? {}).flatMap(([k, x]) => {
    const value = read(x);
    return value === undefined ? [] : [[k, value] as const];
  });
  return entries.length ? Object.fromEntries(entries) : undefined;
}

function mode(v: unknown): ModeStats | null {
  const o = obj(v);
  const n = num(o?.n);
  // A mode with no scored claims carries no information.
  if (!o || !n || (num(o.exact) === undefined && num(o.correct) === undefined)) return null;
  const gold = numbers(o.gold, "n", "exact", "with_search");
  return {
    n,
    errors: num(o.errors),
    exact: num(o.exact),
    correct: num(o.correct),
    abstain_rate: num(o.abstain_rate),
    avg_cost_usd: num(o.avg_cost_usd),
    avg_model_cost_usd: num(o.avg_model_cost_usd),
    avg_search_cost_usd: num(o.avg_search_cost_usd),
    avg_time_s: num(o.avg_time_s),
    agreement_rate: num(o.agreement_rate),
    debate_rate: num(o.debate_rate),
    byLabel: mapped(o.by_label, (x) => num(obj(x)?.n)),
    byKind: mapped(o.by_kind, (x) => numbers(x, "n", "exact")),
    confusion: mapped(o.confusion, (x) => numbers(x, ...LABELS)),
    stages: stages(o.stages),
    gold: gold?.n ? gold : undefined,
  };
}

function setResult(name: string, v: unknown): SetResult | null {
  const o = obj(v);
  if (!o) return null;
  const [single, jury, models] = [mode(o.single), mode(o.jury), obj(o.models)];
  if (!single && !jury) return null;
  return {
    name,
    single,
    jury,
    n: num(o.n) ?? Math.max(single?.n ?? 0, jury?.n ?? 0),
    claimsTotal: num(o.claims_total),
    date: str(o.date),
    models: models && { fast: str(models.fast), judge: str(models.judge) },
    labels: numbers(o.labels, "total", "checked_by_two"),
    paired: numbers(obj(o.paired)?.exact, "n", "single_only", "jury_only", "p_value"),
  };
}

export function parseBenchmark(data: Benchmark | null | undefined): BenchmarkSummary | null {
  const o = obj(data);
  if (!o) return null;
  const files = obj(o.sets) ?? { core: o };
  const sets = SETS.flatMap(({ name }) => setResult(name, files[name]) ?? []);
  const headline = sets.at(-1);
  return headline ? { headline, sets, rule: str(o.rule) } : null;
}

// ---------------------------------------------------------------- numbers and words

export function pct(v: number): string {
  return `${(v * 100).toFixed(1)}%`;
}

const Z95 = 1.959964;

/** 95% confidence interval (Wilson score) for k right out of n, like scripts/bench/scoring.py. */
export function wilson(k: number, n: number): [number, number] {
  const p = k / n;
  const z2 = Z95 ** 2;
  const centre = p + z2 / (2 * n);
  const margin = Z95 * Math.sqrt((p * (1 - p)) / n + z2 / (4 * n * n));
  const scale = 1 + z2 / n;
  return [Math.max(0, (centre - margin) / scale), Math.min(1, (centre + margin) / scale)];
}

export interface Score {
  right: number;
  n: number;
  share: number;
  interval: [number, number];
  rule: "exact" | "lenient";
}

/** The exact score, or the lenient one for a result that has no other. */
export function score(m: ModeStats): Score {
  const right = m.exact ?? m.correct ?? 0;
  return {
    right,
    n: m.n,
    share: right / m.n,
    interval: wilson(right, m.n),
    rule: m.exact === undefined ? "lenient" : "exact",
  };
}

export function range([low, high]: [number, number]): string {
  return `${pct(low)} to ${pct(high)}`;
}

/** Whether the jury is better than the single model, without overselling a small gap. */
export function differenceNote({ single, jury, paired }: SetResult): string | null {
  if (!single || !jury) return null;
  if (paired) {
    const { single_only, jury_only, p_value, n } = paired;
    if (single_only + jury_only === 0) return `Both were right on the same claims, out of ${n}.`;
    const p = p_value < 0.001 ? "p < 0.001" : `p = ${p_value.toFixed(3)}`;
    const chance = p_value < 0.05 ? "That is unlikely to be chance" : "That can still be chance";
    return (
      `Of the same ${n} claims, only the jury was right on ${jury_only} and only the single ` +
      `model on ${single_only}. ${chance} (${p}, exact McNemar test).`
    );
  }
  const [a, b] = [score(single), score(jury)];
  if (a.n !== b.n) return null;
  const gap = Math.abs(b.right - a.right);
  if (gap === 0) return `Both were right on ${a.right} of ${a.n} claims.`;
  const who = b.right > a.right ? "The jury" : "The single model";
  // With fewer than 6 claims between them, no split can reach p < 0.05 in a McNemar test.
  const small = gap < 6 ? " A gap this small can be chance." : "";
  return `${who} was right on ${gap} more of the ${a.n} claims.${small}`;
}

/** Who checked the labels. Results without this field are older than the two-person check. */
export function labelNote(labels: SetResult["labels"]): string {
  const one = "written by one person with AI help";
  if (!labels || labels.checked_by_two === 0) {
    return `The labels were ${one}. No second person has checked them yet.`;
  }
  const { total, checked_by_two } = labels;
  if (checked_by_two >= total) return `Two people checked all ${total} labels.`;
  return `Two people checked ${checked_by_two} of ${total} labels. The others were ${one}.`;
}

const LABEL_WORDS: Record<Label, string> = {
  TRUE: "true",
  FALSE: "false",
  MISLEADING: "misleading",
  UNVERIFIED: "not settled by the evidence",
};

/** "The labels: 22 true, 22 false, ... ", or nothing for a result without label counts. */
export function claimsNote(set: SetResult): string {
  const counts = (set.jury ?? set.single)?.byLabel;
  const parts = LABELS.flatMap((l) => (counts?.[l] ? `${counts[l]} ${LABEL_WORDS[l]}` : []));
  return parts.length ? `The labels: ${parts.join(", ")}. ` : "";
}

const KIND_TITLES: Record<string, string> = {
  simple: "Plain fact",
  news: "Recent news",
  hard: "Myth, number or near miss",
  outdated: "No longer true, or only now true",
  context: "Missing context",
  causal: "Cause and effect",
  scope: "Scope: all, first, only, most",
  compound: "Several facts in one claim",
  near_miss: "One detail may be wrong",
  multi_hop: "Needs facts from two places",
  attribution: "Who said, made or did it",
  open_question: "No settled answer",
};

export function kindTitle(kind: string): string {
  return KIND_TITLES[kind] ?? kind.replaceAll("_", " ");
}
