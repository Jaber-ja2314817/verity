import { Link } from "react-router-dom";
import { api, billingApi } from "../../api";
import { formatDay } from "../../lib/format";
import { leaveTo } from "../../lib/leave";
import { blockedReason, formatPrice, planMove, subscriptionNote, usagePercent } from "../../lib/plans";
import { useSite } from "../../lib/site";
import { ghost, link } from "../../lib/ui";
import { useAction } from "../../lib/useAction";
import { useLoad } from "../../lib/useLoad";
import type { Me } from "../../types";
import { FormError } from "../fields";
import LoadError from "../LoadError";
import PlanButton from "../PlanButton";
import Section from "./Section";

const num = (n: number) => n.toLocaleString("en-US");

function UsageBar({ me }: { me: Me }) {
  const { claims_used, claims_remaining, claims_reset_at, checks_today } = me.usage;
  return (
    <div className="mt-5 max-w-md">
      <div className="flex flex-wrap items-baseline justify-between gap-x-4 text-sm">
        <p>
          {num(claims_used)} of {num(me.plan.monthly_claims)} claims used
        </p>
        <p className={claims_remaining > 0 ? "text-muted" : "text-v-misleading"}>{num(claims_remaining)} left</p>
      </div>
      <div
        role="meter"
        aria-label="Claims used this month"
        aria-valuemin={0}
        aria-valuemax={me.plan.monthly_claims}
        aria-valuenow={Math.min(claims_used, me.plan.monthly_claims)}
        className="mt-2 h-1.5 bg-line"
      >
        <div className="h-full bg-accent" style={{ width: `${usagePercent(me)}%` }} />
      </div>
      <p className="mt-2 text-xs text-muted">
        Resets on {formatDay(claims_reset_at, true)} (UTC). Checks today: {num(checks_today)} of{" "}
        {num(me.plan.daily_checks)}.
      </p>
    </div>
  );
}

/** Higher plans with their price; nothing when there are none. */
function HigherPlans({ me }: { me: Me }) {
  const { data, error, reload } = useLoad(api.plans);
  if (error) return <LoadError text={error} onRetry={reload} />;
  const higher = data?.plans.filter((p) => p.price_usd > me.plan.price_usd) ?? [];
  if (higher.length === 0) return null;
  const moves = higher.map((plan) => ({ plan, move: planMove(plan, me) }));
  if (moves.some((m) => m.move === "blocked"))
    return <p className="text-sm text-muted">{blockedReason(me.subscription)}</p>;
  return (
    <ul className="border-t border-line">
      {moves.map(({ plan, move }) => (
        <li key={plan.id} className="flex flex-col gap-3 border-b border-line py-4 sm:flex-row sm:justify-between sm:gap-6">
          <div className="text-sm">
            <p className="font-medium">
              {plan.name}, {formatPrice(plan.price_usd)} a month before tax
            </p>
            <p className="mt-0.5 text-xs text-muted">
              {num(plan.monthly_claims)} claims a month, {num(plan.api_keys)} API keys
            </p>
          </div>
          <div className="sm:max-w-xs">
            {(move === "checkout" || move === "upgrade") && <PlanButton plan={plan} move={move} />}
          </div>
        </li>
      ))}
    </ul>
  );
}

/** `settling`: a payment is on its way, so nothing here may start another one. */
export default function PlanSection({ me, settling }: { me: Me; settling: boolean }) {
  const { billing } = useSite();
  const portal = useAction();
  const note = subscriptionNote(me.subscription);
  return (
    <Section title="Plan and usage">
      <p className="text-lg">
        {me.plan.name}
        {billing && me.plan.price_usd > 0 && (
          <span className="ml-2 text-sm text-muted">{formatPrice(me.plan.price_usd)} a month before tax</span>
        )}
      </p>
      {note && <p className={`mt-1 text-sm ${note.warn ? "text-v-misleading" : "text-muted"}`}>{note.text}</p>}
      <UsageBar me={me} />
      {billing && (
        <div className="mt-6 space-y-5">
          {me.subscription && (
            <div className="space-y-3">
              <button
                type="button"
                disabled={portal.busy}
                className={ghost}
                onClick={() => portal.run(async () => leaveTo((await billingApi.portal()).url))}
              >
                {portal.busy ? "Opening…" : "Manage billing"}
              </button>
              <p className="text-xs text-muted">Change your card, see invoices or cancel your plan.</p>
              <FormError text={portal.error} />
            </div>
          )}
          {!settling && <HigherPlans me={me} />}
          <p className="text-sm">
            <Link to="/pricing" className={link}>
              Compare plans
            </Link>
          </p>
        </div>
      )}
    </Section>
  );
}
