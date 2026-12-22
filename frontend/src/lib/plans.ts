import { ApiError } from "../api";
import { formatDay } from "./format";
import type { Me, Plan, Subscription } from "../types";

const num = (n: number) => n.toLocaleString("en-US");

// ---- prices ----
/** Prices are in US dollars. */
export function formatPrice(usd: number): string {
  return `$${Number.isInteger(usd) ? num(usd) : usd.toFixed(2)}`;
}

/** An amount as the payment provider reports it: ("24.50", "USD") -> "$24.50". */
export function formatAmount(amount: string, currency: string): string {
  return currency === "USD" ? `$${amount}` : `${amount} ${currency}`;
}

// ---- what a plan gives ----
export function planFeatures(plan: Plan): { label: string; value: string }[] {
  return [
    { label: "Claims per month", value: num(plan.monthly_claims) },
    { label: "Checks per day", value: num(plan.daily_checks) },
    { label: "Checks per minute", value: num(plan.rate_per_minute) },
    { label: "API keys", value: num(plan.api_keys) },
  ];
}

// ---- usage ----
export function claimsLeftLine(me: Me): string {
  const { claims_remaining: left, claims_held, claims_reset_at, checks_remaining_today } = me.usage;
  if (left <= 0 && claims_held) return "Your running checks hold your last claims this month. Some may be free again soon.";
  if (left <= 0) return `No claims left this month. They reset on ${formatDay(claims_reset_at, true)} (UTC).`;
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
  | "blocked"; // higher plan, but the subscription can't change right now

/** What this visitor can do about a plan. */
export function planMove(plan: Plan, me: Me | null): PlanMove {
  if (!me) return "signup";
  if (plan.id === me.plan.id) return "current";
  if (plan.price_usd < me.plan.price_usd) return "downgrade";
  const sub = me.subscription;
  if (!isRunning(sub)) return "checkout";
  const steady = sub.status === "active" || sub.status === "trialing";
  return steady && !sub.ends_at ? "upgrade" : "blocked";
}

export function blockedReason(sub: Subscription | null): string {
  if (sub?.status === "past_due") return "You can change plan once the failed payment is settled.";
  if (sub?.status === "paused") return "You can change plan once your subscription is no longer paused.";
  if (sub?.ends_at) return `You can choose another plan after ${formatDay(sub.ends_at)}, when this one ends.`;
  return "You can't change plan right now.";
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
  const usedUp = claims_remaining <= 0 || checks_remaining_today <= 0;
  return site.billing && usedUp ? "plans" : null;
}
