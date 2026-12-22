import { describe, expect, it } from "vitest";
import { ApiError } from "../api";
import type { Me, Plan, Subscription } from "../types";
import {
  awaitedFrom, blockedReason, cancelAnswer, cheapestFit, claimsLeftLine, claimsText, claimStops, deletionNote,
  downgradeText, fitText, formatAmount, formatPrice, hasArrived, planLimits, planMove, pricePerClaim, refusalOffer,
  startClaims, subscriptionNote, usagePercent, yetOrNow,
} from "./plans";

const plan = (id: string, price_usd: number, monthly_claims: number): Plan => ({
  id, name: id, summary: `For ${id}.`, price_usd, monthly_claims, daily_checks: 10, rate_per_minute: 5, api_keys: 1,
});
const [free, mid, top] = [plan("free", 0, 30), plan("mid", 12, 250), plan("top", 49, 1000)];
const sub = (over: Partial<Subscription> = {}): Subscription => ({
  status: "active", plan_id: "mid", period_end: "2027-01-20T12:00:00Z", ends_at: null, ...over,
});
const member = (p: Plan, subscription: Subscription | null = null, used = 12): Me => ({
  user: { email: "a@example.com", created_at: "2026-12-01T00:00:00Z" },
  plan: p,
  largest_plan: p.id === "top",
  usage: {
    month: "2026-12", claims_used: used, claims_remaining: Math.max(0, p.monthly_claims - used),
    claims_reset_at: "2027-01-01T00:00:00+00:00", checks_today: 1, checks_remaining_today: 9,
  },
  subscription,
});

describe("planMove", () => {
  it("asks visitors to sign up", () => {
    expect([free, mid].map((p) => planMove(p, null, true))).toEqual(["signup", "signup"]);
  });
  it("offers a member of the free plan the paid ones", () => {
    expect([free, mid, top].map((p) => planMove(p, member(free), true))).toEqual(["current", "checkout", "checkout"]);
  });
  it("offers a paying member only higher plans", () => {
    const me = member(mid, sub());
    expect([free, mid, top].map((p) => planMove(p, me, true))).toEqual(["downgrade", "current", "upgrade"]);
  });
  it("allows a new plan once the old subscription is over", () => {
    expect(planMove(mid, member(free, sub({ status: "canceled" })), true)).toBe("checkout");
  });
  it.each([
    [sub({ ends_at: "2027-01-20T12:00:00Z" }), /after January 20, 2027/],
    [sub({ status: "past_due" }), /failed payment/],
    [sub({ status: "paused" }), /paused/],
    [sub({ status: "trialing" }), /once your trial is over/],
    [sub({ status: "trialing", ends_at: "2027-01-20T12:00:00Z" }), /after January 20, 2027/],
  ])("does not start a second payment while the subscription can't change", (s, reason) => {
    expect(planMove(top, member(mid, s), true)).toBe("blocked");
    expect(blockedReason(s)).toMatch(reason);
  });
  it("sells nothing while billing is off, but keeps a plan that was paid for", () => {
    const moves = (me: Me | null) => [free, mid, top].map((p) => planMove(p, me, false));
    expect(moves(null)).toEqual(["signup", "unavailable", "unavailable"]);
    expect(moves(member(free))).toEqual(["current", "unavailable", "unavailable"]);
    expect(moves(member(mid, sub()))).toEqual(["downgrade", "current", "unavailable"]);
  });
});

describe("downgradeText", () => {
  it("says how to get to a cheaper plan", () => {
    const me = member(top, sub({ plan_id: "top" }));
    expect(downgradeText(mid, me, true)).toBe("Cancel top first. You can choose mid when it ends.");
    expect(downgradeText(free, me, true)).toBe("To return to free, cancel top on your account page.");
  });
  it("does not send a member to cancel while billing is off", () => {
    expect(downgradeText(free, member(top, sub({ plan_id: "top" })), false)).toBe("You return to free when top ends.");
  });
  it("gives the day once the plan is cancelled", () => {
    const me = member(top, sub({ plan_id: "top", ends_at: "2027-01-20T12:00:00Z" }));
    for (const billing of [true, false]) {
      expect(downgradeText(mid, me, billing)).toBe("You can choose mid after January 20, 2027, when top ends.");
      expect(downgradeText(free, me, billing)).toBe("You return to free on January 20, 2027.");
    }
  });
});

describe("cancelAnswer", () => {
  it("says where to cancel, or that there is nothing to cancel", () => {
    expect(cancelAnswer(null, true)).toMatch(/^On your account page, under Manage billing, at any time\./);
    for (const me of [null, member(free), member(free, sub({ status: "canceled" }))])
      expect(cancelAnswer(me, false)).toMatch(/nothing to cancel/);
  });
  it.each(["active", "trialing", "past_due", "paused"] as const)(
    "never tells a member with a running subscription (%s) that there is nothing to cancel",
    (status) => {
      expect(cancelAnswer(member(mid, sub({ status })), false)).toMatch(/can't be changed or cancelled here/);
    },
  );
  it("gives the day when the subscription is already cancelled", () => {
    const me = member(mid, sub({ ends_at: "2027-01-20T12:00:00Z" }));
    expect(cancelAnswer(me, false)).toMatch(/already cancelled\. It ends on January 20, 2027/);
  });
});

describe("yetOrNow", () => {
  it("does not tell someone who bought a plan that none was ever on sale", () => {
    expect([null, member(free), member(free, sub({ status: "canceled" }))].map(yetOrNow)).toEqual(["yet", "yet", "yet"]);
    expect(yetOrNow(member(mid, sub()))).toBe("right now");
  });
});

describe("the plan that fits", () => {
  const plans = [free, mid, top];
  it("is the cheapest one with enough claims", () => {
    expect([1, 30, 31, 250, 251, 1000].map((n) => cheapestFit(plans, n)?.id)).toEqual([
      "free", "free", "mid", "mid", "top", "top",
    ]);
    expect(cheapestFit(plans, 1001)).toBeNull();
    expect(cheapestFit(plans, Infinity)).toBeNull();
  });
  it("is said in words, also when there is none", () => {
    expect(fitText(plans, 30)).toBe("The free plan is enough.");
    expect(fitText(plans, 31)).toBe("mid is the cheapest plan that fits.");
    expect(fitText(plans, Infinity)).toBe("No plan is big enough.");
    expect([250, 1000, Infinity].map((n) => claimsText(plans, n))).toEqual(["250", "1,000", "More than 1,000"]);
  });
});

describe("claimStops", () => {
  it("gives every plan an equal part of the slider that ends at its limit", () => {
    const stops = claimStops([free, mid, top]);
    expect(stops).toHaveLength(31);
    expect([stops[9], stops[19], stops[29], stops[30]]).toEqual([30, 250, 1000, Infinity]);
    const ids = stops.map((n) => cheapestFit([free, mid, top], n)?.id ?? "none");
    expect(ids).toEqual([...Array(10).fill("free"), ...Array(10).fill("mid"), ...Array(10).fill("top"), "none"]);
  });
  it("offers the round numbers people think of", () => {
    const limits = [30, 250, 1200, 3700];
    const stops = claimStops(limits.map((n, i) => plan(`p${i}`, i, n)));
    const likely = [5, 10, 15, 20, 25, 30, 50, 100, 150, 200, 300, 400, 500, 1000, 1500, 2000, 2500, 3000, 3700];
    expect(stops).toEqual(expect.arrayContaining(likely));
  });
  it.each([
    [[30, 250, 1200, 3700]],
    [[1, 2, 3]],
    [[7, 1_234_567]],
    [[30, 30, 32, 1234, 1240]],
  ])("only rises and reaches every limit (%j)", (limits) => {
    const stops = claimStops(limits.map((n, i) => plan(`p${i}`, i, n)));
    expect(stops.every((n, i) => n > (stops[i - 1] ?? 0))).toBe(true);
    expect(stops.slice(0, -1).every(Number.isInteger)).toBe(true);
    expect(stops).toEqual(expect.arrayContaining([...limits, Infinity]));
  });
});

describe("startClaims", () => {
  const plans = [free, mid, top];
  const fitAtStart = (me: Me | null, wanted: string | null = null) =>
    cheapestFit(plans, startClaims(plans, me, wanted))?.id ?? "none";
  it("is the visitor's own plan, or the free one", () => {
    expect([null, member(free), member(mid)].map((me) => startClaims(plans, me, null))).toEqual([30, 30, 250]);
  });
  it("is the plan named in the address, if there is such a plan", () => {
    expect([fitAtStart(null, "top"), fitAtStart(member(free), "top")]).toEqual(["top", "top"]);
    expect([fitAtStart(null, "gone"), fitAtStart(member(mid), "")]).toEqual(["free", "mid"]);
  });
  it("is a larger plan once all claims of the month are used", () => {
    expect(fitAtStart(member(free, null, 30))).toBe("mid");
    expect(fitAtStart(member(free, null, 400))).toBe("top"); // used on a larger plan that ended
    expect(fitAtStart(member(top, sub(), 1000))).toBe("none");
  });
  it("stays at the own plan while running checks may give claims back", () => {
    const me = member(free, null, 30);
    me.usage.claims_held = 3;
    expect(fitAtStart(me)).toBe("free");
  });
  it("is always a stop of the slider, also when a limit changed after the member was loaded", () => {
    const old = { ...mid, monthly_claims: 230 };
    expect(startClaims(plans, member(old), null)).toBe(250);
    expect(claimStops(plans)).toContain(startClaims(plans, member(old, null, 230), null));
  });
});

describe("claimsLeftLine", () => {
  it("does not call claims gone that a running check may give back", () => {
    const me = member(free, null, 30);
    expect(claimsLeftLine(me)).toMatch(/^No claims left this month/);
    me.usage.claims_held = 3;
    expect(claimsLeftLine(me)).toMatch(/running checks hold/);
    expect(claimsLeftLine(member(free))).toBe("18 of 30 claims left this month.");
  });
});

describe("subscriptionNote", () => {
  it("says what happens next", () => {
    expect(subscriptionNote(null)).toBeNull();
    expect(subscriptionNote(sub())?.text).toBe("Renews on January 20, 2027.");
    expect(subscriptionNote(sub({ status: "trialing" }))?.text).toBe("Your trial runs until January 20, 2027.");
    expect(subscriptionNote(sub({ ends_at: "2027-01-20T12:00:00Z" }))?.text).toBe(
      "Cancelled. You keep this plan until January 20, 2027.",
    );
    expect(subscriptionNote(sub({ status: "canceled" }))?.text).toMatch(/has ended/);
    expect(subscriptionNote(sub({ period_end: null }))).toBeNull();
  });
  it("warns about a failed payment, also when the plan was cancelled", () => {
    expect(subscriptionNote(sub({ status: "past_due" }))).toMatchObject({ warn: true });
    expect(subscriptionNote(sub({ status: "past_due", ends_at: "2027-01-20T12:00:00Z" }))?.text).toMatch(/failed/);
  });
});

describe("deletionNote", () => {
  it("asks to cancel a plan that would still be charged", () => {
    expect(deletionNote(sub())).toMatch(/^Cancel your plan first/);
    expect(deletionNote(sub({ status: "past_due" }))).toMatch(/^Cancel your plan first/);
  });
  it("warns that the rest of the paid time is lost", () => {
    expect(deletionNote(sub({ ends_at: "2027-01-20T12:00:00Z" }))).toMatch(/until January 20, 2027.*you lose the rest/);
  });
  it("says nothing when no plan runs", () => {
    expect([null, sub({ status: "canceled" })].map(deletionNote)).toEqual([null, null]);
  });
});

describe("usage", () => {
  it("says what is left", () => {
    expect(claimsLeftLine(member(top, null, 12))).toBe("988 of 1,000 claims left this month.");
    expect(claimsLeftLine(member(free, null, 30))).toBe(
      "No claims left this month. They reset on January 1, 2027 (UTC).",
    );
    const me = member(free);
    me.usage.checks_remaining_today = 0;
    expect(claimsLeftLine(me)).toMatch(/No checks left today/);
  });
  it("never fills the bar past its end after moving to a smaller plan", () => {
    expect(usagePercent(member(free, null, 12))).toBe(40);
    expect(usagePercent(member(free, null, 200))).toBe(100);
  });
});

describe("prices", () => {
  it("formats plan prices and provider amounts", () => {
    expect([0, 12, 24.5, 1200].map(formatPrice)).toEqual(["$0", "$12", "$24.50", "$1,200"]);
    expect(formatAmount("24.50", "USD")).toBe("$24.50");
    expect(formatAmount("24.50", "EUR")).toBe("24.50 EUR");
  });
  it("gives the price of one claim, for paid plans only", () => {
    expect(pricePerClaim(free)).toBeNull();
    expect([mid, top, plan("small", 12, 10)].map(pricePerClaim)).toEqual(["4.8¢", "4.9¢", "$1.20"]);
  });
  it("compares every plan on the same lines", () => {
    expect(planLimits(top).map((f) => f.label)).toEqual(planLimits(free).map((f) => f.label));
    const keys = { ...top, api_keys: 1200 };
    expect(planLimits(keys).at(-1)).toEqual({ label: "API keys", value: "1,200" });
  });
});

describe("waiting for a payment", () => {
  it("reads what to wait for from the address", () => {
    expect(awaitedFrom(new URLSearchParams("paid=1"))).toEqual({ kind: "payment" });
    expect(awaitedFrom(new URLSearchParams("upgraded=top"))).toEqual({ kind: "upgrade", planId: "top" });
    expect(awaitedFrom(new URLSearchParams("paid=0"))).toBeNull();
  });
  it("sees the payment or the new plan arrive", () => {
    expect(hasArrived(member(free), { kind: "payment" })).toBe(false);
    expect(hasArrived(member(free, sub({ status: "canceled" })), { kind: "payment" })).toBe(false);
    expect(hasArrived(member(mid, sub()), { kind: "payment" })).toBe(true);
    expect(hasArrived(member(mid, sub()), { kind: "upgrade", planId: "top" })).toBe(false);
    expect(hasArrived(member(top, sub({ plan_id: "top" })), { kind: "upgrade", planId: "top" })).toBe(true);
  });
});

describe("refusalOffer", () => {
  const limit = new ApiError("Limit.", 429);
  const on = { accounts: true, billing: true };
  it("offers signing in to visitors, plans to members who used everything", () => {
    expect(refusalOffer(limit, { ...on, me: null })).toBe("sign-in");
    expect(refusalOffer(limit, { ...on, me: member(free, null, 30) })).toBe("plans");
  });
  it("offers nothing when only waiting helps, or nothing is for sale", () => {
    expect(refusalOffer(limit, { ...on, me: member(free, null, 3) })).toBeNull();
    expect(refusalOffer(limit, { ...on, me: member(top, sub(), 1000) })).toBeNull(); // no larger plan
    const held = new ApiError("Running checks hold your last claims.", 429, 30);
    expect(refusalOffer(held, { ...on, me: member(free, null, 30) })).toBeNull();
    expect(refusalOffer(limit, { accounts: true, billing: false, me: member(free, null, 30) })).toBeNull();
    expect(refusalOffer(limit, { accounts: false, billing: false, me: null })).toBeNull();
    expect(refusalOffer(new ApiError("Down.", 503), { ...on, me: null })).toBeNull();
    expect(refusalOffer(new Error("x"), { ...on, me: null })).toBeNull();
  });
});
