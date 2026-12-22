import { describe, expect, it } from "vitest";
import { ApiError } from "../api";
import type { Me, Plan, Subscription } from "../types";
import {
  awaitedFrom, blockedReason, claimsLeftLine, deletionNote, formatAmount, formatPrice, hasArrived, planFeatures, planMove,
  refusalOffer, subscriptionNote, usagePercent,
} from "./plans";

const plan = (id: string, price_usd: number, monthly_claims: number): Plan => ({
  id, name: id, price_usd, monthly_claims, daily_checks: 10, rate_per_minute: 5, api_keys: 1,
});
const [free, mid, top] = [plan("free", 0, 30), plan("mid", 12, 250), plan("top", 49, 1000)];
const sub = (over: Partial<Subscription> = {}): Subscription => ({
  status: "active", plan_id: "mid", period_end: "2027-01-20T12:00:00Z", ends_at: null, ...over,
});
const member = (p: Plan, subscription: Subscription | null = null, used = 12): Me => ({
  user: { email: "a@example.com", created_at: "2026-12-01T00:00:00Z" },
  plan: p,
  usage: {
    month: "2026-12", claims_used: used, claims_remaining: Math.max(0, p.monthly_claims - used),
    claims_reset_at: "2027-01-01T00:00:00+00:00", checks_today: 1, checks_remaining_today: 9,
  },
  subscription,
});

describe("planMove", () => {
  it("asks visitors to sign up", () => {
    expect([free, mid].map((p) => planMove(p, null))).toEqual(["signup", "signup"]);
  });
  it("offers a member of the free plan the paid ones", () => {
    expect([free, mid, top].map((p) => planMove(p, member(free)))).toEqual(["current", "checkout", "checkout"]);
  });
  it("offers a paying member only higher plans", () => {
    const me = member(mid, sub());
    expect([free, mid, top].map((p) => planMove(p, me))).toEqual(["downgrade", "current", "upgrade"]);
  });
  it("allows a new plan once the old subscription is over", () => {
    expect(planMove(mid, member(free, sub({ status: "canceled" })))).toBe("checkout");
  });
  it.each([
    [sub({ ends_at: "2027-01-20T12:00:00Z" }), /after January 20, 2027/],
    [sub({ status: "past_due" }), /failed payment/],
    [sub({ status: "paused" }), /paused/],
  ])("does not start a second payment while the subscription can't change", (s, reason) => {
    expect(planMove(top, member(mid, s))).toBe("blocked");
    expect(blockedReason(s)).toMatch(reason);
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
  it("compares every plan on the same lines", () => {
    expect(planFeatures(top).map((f) => f.label)).toEqual(planFeatures(free).map((f) => f.label));
    expect(planFeatures(top)[0]).toEqual({ label: "Claims per month", value: "1,000" });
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
    const held = new ApiError("Running checks hold your last claims.", 429, 30);
    expect(refusalOffer(held, { ...on, me: member(free, null, 30) })).toBeNull();
    expect(refusalOffer(limit, { accounts: true, billing: false, me: member(free, null, 30) })).toBeNull();
    expect(refusalOffer(limit, { accounts: false, billing: false, me: null })).toBeNull();
    expect(refusalOffer(new ApiError("Down.", 503), { ...on, me: null })).toBeNull();
    expect(refusalOffer(new Error("x"), { ...on, me: null })).toBeNull();
  });
});
