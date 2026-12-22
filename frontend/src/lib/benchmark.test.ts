import { describe, expect, it } from "vitest";
import {
  claimsNote, differenceNote, kindTitle, labelNote, parseBenchmark, pct, range, score, wilson,
  type SetResult,
} from "./benchmark";

const mode = (extra: object = {}) => ({ n: 80, errors: 0, exact: 50, correct: 55, ...extra });
const set = (extra: object = {}) => ({
  n: 80, claims_total: 80, date: "2000-01-01", models: { fast: "x/a", judge: "x/b" },
  single: mode(), jury: mode({ exact: 60 }), ...extra,
});

describe("parseBenchmark", () => {
  it("returns null when there is nothing to show", () => {
    for (const empty of [null, undefined, {}, { sets: {} }, { sets: { tough: {} } }, { sets: "x" }]) {
      expect(parseBenchmark(empty as never)).toBeNull();
    }
    expect(parseBenchmark({ single: { n: 0, errors: 2 }, jury: { n: 0 } })).toBeNull();
  });

  it("reads the first published format as the core set", () => {
    const b = parseBenchmark({
      single: { n: 46, errors: 0, correct: 44, accuracy: 0.9565, avg_cost_usd: 0.0007 },
      jury: { n: 46, errors: 0, correct: 46, accuracy: 1, agreement_rate: 0.9565 },
      n: 46, claims_total: 46, date: "2000-01-01", models: { fast: "x/a", judge: "x/b" },
      rule: "old rule", description: "46 human-labeled claims",
    })!;
    expect(b.sets).toHaveLength(1);
    expect(b.headline).toMatchObject({ name: "core", n: 46, claimsTotal: 46, date: "2000-01-01" });
    expect(claimsNote(b.headline)).toBe("");
    expect(score(b.headline.jury!)).toMatchObject({ right: 46, n: 46, rule: "lenient" });
    expect(b.headline.jury!.stages).toBeUndefined();
    // The old text said "human-labeled". The page writes its own from the numbers.
    expect(JSON.stringify(b)).not.toContain("human-labeled");
  });

  it("orders the sets and puts the hardest one first in line", () => {
    const b = parseBenchmark({ version: 2, rule: "r", sets: { tough: set(), core: set(), other: set() } })!;
    expect(b.sets.map((s) => s.name)).toEqual(["core", "tough"]);
    expect(b.headline.name).toBe("tough");
    expect(b.rule).toBe("r");
  });

  it("reads the stage, kind, label and pair data", () => {
    const stages = {
      search: { n: 64, page: 30, site: 10, none: 24, no_sources: 0 },
      reading: { n: 64, right_quote: 50, quotes: 300, dropped_quotes: 12 },
      judging: { n: 66, exact: 50 },
      misses: { search: 10, reading: 4, judging: 16 },
    };
    const jury = mode({
      stages,
      gold: { n: 78, exact: 60, with_search: 50, page_not_loaded: 2 },
      by_kind: { causal: { n: 10, exact: 5, correct: 6 }, broken: { n: "10" } },
      by_label: { TRUE: { n: 40, exact: 30 }, UNVERIFIED: { n: 40, exact: 20 } },
      confusion: { TRUE: { TRUE: 30, FALSE: 5, MISLEADING: 5, UNVERIFIED: 0 } },
    });
    const { headline } = parseBenchmark({
      sets: { tough: set({ jury, labels: { total: 80, checked_by_two: 3 }, paired: { exact: { n: 80, single_only: 2, jury_only: 12, p_value: 0.013 } } }) },
    })!;
    expect(headline.jury!.stages!.misses).toEqual({ search: 10, reading: 4, judging: 16 });
    expect(headline.jury!.gold).toEqual({ n: 78, exact: 60, with_search: 50 });
    expect(headline.jury!.byKind).toEqual({ causal: { n: 10, exact: 5 } });
    expect(headline.jury!.confusion!.TRUE!.FALSE).toBe(5);
    expect(headline.labels).toEqual({ total: 80, checked_by_two: 3 });
    expect(headline.paired?.jury_only).toBe(12);
    expect(claimsNote(headline)).toBe("The labels: 40 true, 40 not settled by the evidence. ");
  });

  it("drops fields and tables with wrong types instead of failing", () => {
    const { headline } = parseBenchmark({
      sets: { hard: set({ jury: mode({ avg_cost_usd: "1", stages: { search: { n: 1 } }, gold: { n: 0 }, confusion: [] }), single: { n: "80" }, models: "x", labels: 5 }) },
    })!;
    expect(headline.single).toBeNull();
    expect(headline.jury).toMatchObject({ n: 80, exact: 50 });
    expect(headline.jury!.avg_cost_usd).toBeUndefined();
    expect(headline.jury!.stages).toBeUndefined();
    expect(headline.jury!.gold).toBeUndefined();
    expect(headline.models).toBeUndefined();
    expect(headline.labels).toBeUndefined();
  });
});

describe("numbers", () => {
  it("gives the same intervals as the Python side", () => {
    const rounded = (k: number, n: number) => wilson(k, n).map((x) => Number(x.toFixed(4)));
    expect(rounded(8, 10)).toEqual([0.4902, 0.9433]);
    expect(rounded(46, 46)).toEqual([0.9229, 1]);
    expect(rounded(44, 46)).toEqual([0.8547, 0.988]);
    expect(rounded(0, 10)).toEqual([0, 0.2775]);
  });
  it("prefers the exact score", () => {
    expect(score({ n: 80, exact: 40, correct: 60 })).toMatchObject({ right: 40, share: 0.5, rule: "exact" });
  });
  it("formats shares", () => {
    expect(pct(0.8333)).toBe("83.3%");
    expect(range([0.5, 1])).toBe("50.0% to 100.0%");
  });
});

describe("words", () => {
  const result = (s: Partial<SetResult>): SetResult => ({ name: "core", n: 0, single: null, jury: null, ...s });

  it("does not oversell a small gap", () => {
    const old = result({ single: { n: 46, correct: 44 }, jury: { n: 46, correct: 46 } });
    expect(differenceNote(old)).toBe("The jury was right on 2 more of the 46 claims. A gap this small can be chance.");
    expect(differenceNote(result({ single: { n: 46, correct: 30 }, jury: { n: 46, correct: 46 } }))).not.toContain("chance");
    expect(differenceNote(result({ single: { n: 9, correct: 8 }, jury: { n: 9, correct: 8 } }))).toContain("Both were right on 8 of 9");
    expect(differenceNote(result({ jury: { n: 46, correct: 46 } }))).toBeNull();
  });
  it("uses the paired test when there is one", () => {
    const both = { single: { n: 80, exact: 50 }, jury: { n: 80, exact: 60 } };
    const pair = (single_only: number, jury_only: number, p_value: number) =>
      differenceNote(result({ ...both, paired: { n: 80, single_only, jury_only, p_value } }));
    expect(pair(2, 12, 0.0129)).toContain("unlikely to be chance (p = 0.013");
    expect(pair(7, 12, 0.3593)).toContain("can still be chance (p = 0.359");
    expect(pair(0, 30, 0)).toContain("p < 0.001");
    expect(pair(0, 0, 1)).toBe("Both were right on the same claims, out of 80.");
  });
  it("states who checked the labels", () => {
    const alone = "The labels were written by one person with AI help. No second person has checked them yet.";
    expect(labelNote(undefined)).toBe(alone);
    expect(labelNote({ total: 80, checked_by_two: 0 })).toBe(alone);
    expect(labelNote({ total: 80, checked_by_two: 30 })).toBe(
      "Two people checked 30 of 80 labels. The others were written by one person with AI help.",
    );
    expect(labelNote({ total: 80, checked_by_two: 80 })).toBe("Two people checked all 80 labels.");
  });
  it("names unknown kinds as they are", () => {
    expect(kindTitle("causal")).toBe("Cause and effect");
    expect(kindTitle("new_kind")).toBe("new kind");
  });
});
