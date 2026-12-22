import { Link } from "react-router-dom";
import { withNext } from "../../lib/nextPath";
import {
  blockedReason, claimsLeftLine, downgradeText, formatPrice, num, planLimits, planMove, pricePerClaim, yetOrNow,
} from "../../lib/plans";
import { button, link, outline } from "../../lib/ui";
import type { Me, Plan } from "../../types";
import PlanButton from "../PlanButton";

/** What this visitor can do about a plan. `look`: the classes of the button, if there is one. */
function PlanAction({ plan, me, billing, look }: { plan: Plan; me: Me | null; billing: boolean; look: string }) {
  const move = planMove(plan, me, billing);
  if (move === "checkout" || move === "upgrade") return <PlanButton plan={plan} move={move} look={look} />;
  if (move === "signup")
    return (
      <Link to={plan.price_usd > 0 ? withNext("/signup", `/pricing?plan=${plan.id}`) : "/signup"} className={look}>
        {plan.price_usd > 0 ? `Sign up for ${plan.name}` : "Create a free account"}
      </Link>
    );
  // Texts start at the height of the words in a button, so that all cards line up.
  if (move === "unavailable") return <p className="pt-2.5 text-sm text-note">Not on sale {yetOrNow(me)}</p>;
  if (move === "current" && me)
    return (
      <p className="pt-2 text-sm leading-relaxed">
        {claimsLeftLine(me)}{" "}
        <Link to="/account" className={link}>
          Your account
        </Link>
      </p>
    );
  return (
    <p className="pt-2 text-sm leading-relaxed text-muted">
      {move === "downgrade" && me ? downgradeText(plan, me, billing) : blockedReason(me?.subscription ?? null)}
    </p>
  );
}

/** Hangs from the top edge of the card and takes no room, so nothing moves with the slider. */
function Tag({ mine, fits }: { mine: boolean; fits: boolean }) {
  if (!mine && !fits) return null;
  return (
    <span
      className={`absolute top-0 left-5 border border-t-0 border-accent px-1.5 text-[11px] leading-5 ${fits ? "bg-accent text-on-accent" : "text-accent"}`}
    >
      {mine ? "Your plan" : "Cheapest that fits"}
    </span>
  );
}

function PlanCard({ plan, me, billing, fits }: { plan: Plan; me: Me | null; billing: boolean; fits: boolean }) {
  const perClaim = pricePerClaim(plan);
  const main = fits || !billing; // while nothing is on sale, the free account is the one button there is
  return (
    // The rows are shared with the other cards, so the same facts are at the same height.
    <li
      className={`relative row-span-5 grid grid-cols-[1fr_auto] grid-rows-subgrid items-baseline gap-4 p-5 pt-8 transition-colors sm:max-lg:last:odd:col-span-2 lg:row-span-6 lg:grid-cols-1 ${fits ? "bg-surface" : "bg-paper"}`}
    >
      <div>
        <h2 className="font-serif text-2xl font-light">{plan.name}</h2>
        <Tag mine={plan.id === me?.plan.id} fits={fits} />
      </div>
      <p className="col-span-full text-sm leading-relaxed text-muted">{plan.summary}</p>
      <p className="max-lg:col-start-2 max-lg:row-start-1 max-lg:text-right">
        <span className="font-serif text-3xl font-light tabular-nums">{formatPrice(plan.price_usd)}</span>
        <span className="block text-xs text-muted">a month{perClaim && ", before tax"}</span>
      </p>
      <div className="col-span-full">
        <p className="text-sm">
          <span className="font-serif text-3xl font-light text-accent tabular-nums max-lg:mr-1 lg:block">
            {num(plan.monthly_claims)}
          </span>{" "}
          claims a month
        </p>
        {perClaim && (
          <p className="mt-0.5 text-xs text-muted tabular-nums">{perClaim} a claim if you use them all</p>
        )}
      </div>
      <dl className="col-span-full text-sm">
        {planLimits(plan).map((f) => (
          <div key={f.label} className="flex justify-between gap-3 border-t border-line py-2">
            <dt className="text-muted">{f.label}</dt>
            <dd className="tabular-nums">{f.value}</dd>
          </div>
        ))}
      </dl>
      <div className="col-span-full self-start">
        <PlanAction plan={plan} me={me} billing={billing} look={`${main ? button : outline} w-full px-2!`} />
      </div>
    </li>
  );
}

/** The plans side by side, or below each other on a phone. `fit`: the one the slider points at. */
export default function PlanCards({
  plans,
  me,
  billing,
  fit,
}: {
  plans: Plan[];
  me: Me | null;
  billing: boolean;
  fit: Plan | null;
}) {
  return (
    <ul className="grid gap-px border border-line bg-line sm:grid-cols-2 lg:auto-cols-fr lg:grid-flow-col lg:grid-cols-none">
      {plans.map((p) => (
        <PlanCard key={p.id} plan={p} me={me} billing={billing} fits={p.id === fit?.id} />
      ))}
    </ul>
  );
}
