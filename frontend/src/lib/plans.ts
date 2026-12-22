import { ApiError } from "../api";
import { formatDay } from "./format";
import type { Me, Plan, Subscription } from "../types";

export const num = (n: number) => n.toLocaleString("en-US");

// ---- prices ----
/** Prices are in US dollars. */
export function formatPrice(usd: number): string {
  return `$${Number.isInteger(usd) ? num(usd) : usd.toFixed(2)}`;
}

/** An amount as the payment provider reports it: ("24.50", "USD") -> "$24.50". */
export function formatAmount(amount: string, currency: string): string {
  return currency === "USD" ? `$${amount}` : `${amount} ${currency}`;
}

/** What a claim costs when all claims of the plan are used: "4.8¢". Null for a free plan. */
export function pricePerClaim(plan: Plan): string | null {
  if (plan.price_usd <= 0) return null;
  const cents = (plan.price_usd / plan.monthly_claims) * 100;
  return cents < 100 ? `${cents.toFixed(1)}¢` : `$${(cents / 100).toFixed(2)}`;
}

// ---- what a plan gives ----
/** What differs between plans besides the claims a month. */
export function planLimits(plan: Plan): { label: string; value: string }[] {
  return [
    { label: "Checks a day", value: num(plan.daily_checks) },
    { label: "Checks a minute", value: num(plan.rate_per_minute) },
    { label: "API keys", value: num(plan.api_keys) },
  ];
}

// ---- which plan fits ----
const STOPS_PER_PLAN = 10;
const ROUND = [10_000, 5000, 1000, 500, 100, 50, 10, 5];

/** The roundest whole number that is more than `above` and at most `upTo`: (184, 206) -> 200. */
function roundest(above: number, upTo: number): number {
  const multiple = (step: number) => Math.floor(upTo / step) * step;
  return multiple(ROUND.find((step) => multiple(step) > above) ?? 1);
}

/** The numbers of claims the slider on the pricing page can stop at. Every plan gets an equal
 * part of the slider, however large it is, and its own limit is the last stop in that part. The
 * very end is Infinity: more than any plan has. */
export function claimStops(plans: Plan[]): number[] {
  const stops: number[] = [];
  let from = 0;
  for (const { monthly_claims: limit } of plans) {
    let above = from;
    for (let i = 1; i < STOPS_PER_PLAN; i++) {
      const upTo = Math.floor(from + ((limit - from) * i) / STOPS_PER_PLAN);
      if (upTo > above) stops.push(roundest(above, upTo)); // a very small plan has fewer stops
      above = upTo;
    }
    if (limit > from) stops.push(limit);
    from = limit;
  }
  return [...stops, Infinity];
}

/** Where the slider starts: at the plan named in the address, or else at the visitor's own plan
 * (the free one without an account), so nobody is steered to a dearer plan. Their own plan is no
 * answer once its claims are used up: then it starts at the first stop above what they used. */
export function startClaims(plans: Plan[], me: Me | null, wanted: string | null): number {
  const named = plans.find((p) => p.id === wanted);
  if (named) return named.monthly_claims;
  if (me && usedUp(me)) return claimStops(plans).find((n) => n > me.usage.claims_used) ?? Infinity;
  return (plans.find((p) => p.id === me?.plan.id) ?? plans[0]).monthly_claims;
}

const largest = (plans: Plan[]) => Math.max(...plans.map((p) => p.monthly_claims));

export function claimsText(plans: Plan[], claims: number): string {
  return Number.isFinite(claims) ? num(claims) : `More than ${num(largest(plans))}`;
}

/** The cheapest plan with this many claims a month, or null when no plan has them. The server
 * lists the plans from the cheapest to the dearest. */
export function cheapestFit(plans: Plan[], claims: number): Plan | null {
  return plans.find((p) => p.monthly_claims >= claims) ?? null;
}

/** The slider's answer in words. Short, so that it stays on one line next to a moving slider. */
export function fitText(plans: Plan[], claims: number): string {
  const plan = cheapestFit(plans, claims);
  if (!plan) return "No plan is big enough.";
  return plan.price_usd > 0 ? `${plan.name} is the cheapest plan that fits.` : `The ${plan.name} plan is enough.`;
}

// ---- usage ----
/** All claims of the month are gone. Not when running checks hold some that may come back. */
const usedUp = ({ usage }: Me) => usage.claims_remaining <= 0 && !usage.claims_held;

export function claimsLeftLine(me: Me): string {
  const { claims_remaining: left, claims_reset_at, checks_remaining_today } = me.usage;
  if (usedUp(me)) return `No claims left this month. They reset on ${formatDay(claims_reset_at, true)} (UTC).`;
  if (left <= 0) return "Your running checks hold your last claims this month. Some may be free again soon.";
  if (checks_remaining_today <= 0) return "No checks left today. They reset at 00:00 UTC.";
  return `${num(left)} of ${num(me.plan.monthly_claims)} claims left this month.`;
}

/** How full the claims bar is. Use can exceed the plan after moving to a smaller one. */
export function usagePercent(me: Me): number {
  return Math.min(100, Math.round((me.usage.claims_used / me.plan.monthly_claims) * 100));
}

// ---- subscription ----
/** The provider still runs it. "canceled" means it is over; one cancelled for later still runs. */
export function isRunning(sub: Subscription | null): sub is Subscription {
  return sub !== null && sub.status !== "canceled";
}

export function subscriptionNote(sub: Subscription | null): { text: string; warn: boolean } | null {
  if (!sub) return null;
  if (sub.status === "canceled") return { text: "Your subscription has ended.", warn: false };
  if (sub.status === "past_due")
    return {
      text: "Your last payment failed. Your plan still works while the payment is tried again. Check your card under Manage billing.",
      warn: true,
    };
  if (sub.status === "paused") return { text: "Your subscription is paused.", warn: true };
  if (sub.ends_at)
    return { text: `Cancelled. You keep this plan until ${formatDay(sub.ends_at)}.`, warn: false };
  if (!sub.period_end) return null;
  const until = formatDay(sub.period_end);
  return { text: sub.status === "trialing" ? `Your trial runs until ${until}.` : `Renews on ${until}.`, warn: false };
}

/** What deleting the account means for a plan that still runs. */
export function deletionNote(sub: Subscription | null): string | null {
  if (!isRunning(sub)) return null;
  if (!sub.ends_at) return "Cancel your plan first, under Manage billing.";
  return `You keep your plan until ${formatDay(sub.ends_at)}. If you delete your account before then, you lose the rest of the time you paid for.`;
}

export type PlanMove =
  | "signup" // no account yet
  | "current"
  | "checkout" // first paid plan
  | "upgrade" // running subscription, higher plan: charged for the rest of the period
  | "downgrade" // only possible once the current plan has ended
  | "blocked" // higher plan, but the subscription can't change right now
  | "unavailable"; // a paid plan while nothing is on sale

/** What this visitor can do about a plan. `billing`: paid plans can be bought. */
export function planMove(plan: Plan, me: Me | null, billing: boolean): PlanMove {
  if (plan.id === me?.plan.id) return "current";
  if (!billing && plan.price_usd > 0) return "unavailable";
  if (!me) return "signup";
  if (plan.price_usd < me.plan.price_usd) return "downgrade";
  const sub = me.subscription;
  if (!isRunning(sub)) return "checkout";
  return sub.status === "active" && !sub.ends_at ? "upgrade" : "blocked"; // what the server accepts
}

export function blockedReason(sub: Subscription | null): string {
  if (sub?.status === "past_due") return "You can change plan once the failed payment is settled.";
  if (sub?.status === "paused") return "You can change plan once your subscription is no longer paused.";
  if (sub?.ends_at) return `You can choose another plan after ${formatDay(sub.ends_at)}, when this one ends.`;
  if (sub?.status === "trialing") return "You can change plan once your trial is over.";
  return "You can't change plan right now.";
}

/** How a member gets to a cheaper plan. While billing is off nothing can be cancelled here. */
export function downgradeText(plan: Plan, me: Me, billing: boolean): string {
  const end = isRunning(me.subscription) ? me.subscription.ends_at : null;
  if (plan.price_usd <= 0) {
    if (end) return `You return to ${plan.name} on ${formatDay(end)}.`;
    if (!billing) return `You return to ${plan.name} when ${me.plan.name} ends.`;
    return `To return to ${plan.name}, cancel ${me.plan.name} on your account page.`;
  }
  if (end) return `You can choose ${plan.name} after ${formatDay(end)}, when ${me.plan.name} ends.`;
  return `Cancel ${me.plan.name} first. You can choose ${plan.name} when it ends.`;
}

/** Billing can also be switched off after plans were sold. Those members bought theirs, so for
 * them paid plans are not on sale "right now" instead of "yet". */
export const yetOrNow = (me: Me | null) => (isRunning(me?.subscription ?? null) ? "right now" : "yet");

/** The answer to "How do I cancel?". */
export function cancelAnswer(me: Me | null, billing: boolean): string {
  if (billing)
    return "On your account page, under Manage billing, at any time. You keep the plan until the paid period ends, then your account returns to the free plan. To move to a smaller plan, cancel first and choose the smaller one after that.";
  const sub = me?.subscription ?? null;
  if (!isRunning(sub))
    return "The free plan costs nothing, so there is nothing to cancel. Once paid plans are on sale, you cancel on your account page and keep the plan until the paid period ends.";
  if (sub.ends_at)
    return `Your subscription is already cancelled. It ends on ${formatDay(sub.ends_at)}, then your account returns to the free plan.`;
  return "Billing is switched off on this site right now, so your subscription can't be changed or cancelled here. That does not end it.";
}

// ---- waiting for a payment to arrive ----
/** What /account waits for: a first payment, or an upgrade to a plan. */
export type Awaited = { kind: "payment" } | { kind: "upgrade"; planId: string };

export function awaitedFrom(params: URLSearchParams): Awaited | null {
  if (params.get("paid") === "1") return { kind: "payment" };
  const planId = params.get("upgraded");
  return planId ? { kind: "upgrade", planId } : null;
}

export function hasArrived(me: Me, awaited: Awaited): boolean {
  if (awaited.kind === "upgrade") return me.plan.id === awaited.planId;
  return me.subscription?.status === "active" || me.subscription?.status === "trialing";
}

// ---- a refused check ----
export type Offer = "sign-in" | "plans";

/** What could help someone whose check was refused; null when waiting is the only answer. */
export function refusalOffer(
  e: unknown,
  site: { accounts: boolean; billing: boolean; me: Me | null },
): Offer | null {
  if (!(e instanceof ApiError) || e.status !== 429 || !site.accounts) return null;
  if (!site.me) return "sign-in";
  // Running checks can hold the last claims for a moment. A bigger plan is no answer to that.
  if (e.retryAfter !== undefined && e.retryAfter <= 60) return null;
  const { claims_remaining, checks_remaining_today } = site.me.usage;
  const nothingLeft = claims_remaining <= 0 || checks_remaining_today <= 0;
  return site.billing && nothingLeft && !site.me.largest_plan ? "plans" : null;
}
