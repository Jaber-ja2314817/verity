import { Link } from "react-router-dom";
import { api } from "../api";
import AccountsOnly from "../components/AccountsOnly";
import LoadError from "../components/LoadError";
import PlanButton from "../components/PlanButton";
import { blockedReason, formatPrice, planFeatures, planMove } from "../lib/plans";
import { useSite } from "../lib/site";
import { button, link, title } from "../lib/ui";
import { useLoad } from "../lib/useLoad";
import { useTitle } from "../lib/useTitle";
import type { Me, Plan } from "../types";

const UNIT = "A claim is one factual statement. A check covers up to 3.";

function Features({ plan }: { plan: Plan }) {
  return (
    <dl className="text-sm">
      {planFeatures(plan).map((f) => (
        <div key={f.label} className="flex justify-between gap-4 border-t border-line py-2">
          <dt className="text-muted">{f.label}</dt>
          <dd className="tabular-nums">{f.value}</dd>
        </div>
      ))}
    </dl>
  );
}

function PlanAction({ plan, me }: { plan: Plan; me: Me | null }) {
  const move = planMove(plan, me);
  if (move === "checkout" || move === "upgrade") return <PlanButton plan={plan} move={move} />;
  if (move === "signup")
    return (
      <Link to={plan.price_usd > 0 ? "/signup?next=/pricing" : "/signup"} className={button}>
        {plan.price_usd > 0 ? `Sign up for ${plan.name}` : "Create a free account"}
      </Link>
    );
  return (
    <p className="text-sm leading-relaxed text-muted">
      {move === "current" && <span className="text-accent">This is your plan.</span>}
      {move === "blocked" && blockedReason(me?.subscription ?? null)}
      {move === "downgrade" &&
        (plan.price_usd > 0
          ? `To move to ${plan.name}: cancel ${me?.plan.name} on your account page, keep it until the paid period ends, then choose ${plan.name}.`
          : `You return to ${plan.name} when a cancelled plan ends.`)}
    </p>
  );
}

function PaidPlans({ plans, me }: { plans: Plan[]; me: Me | null }) {
  return (
    <>
      <h1 className={title}>Plans</h1>
      <p className="mt-4 text-base text-muted">{UNIT}</p>
      <ul className="mt-10 grid border-y border-line md:auto-cols-fr md:grid-flow-col">
        {plans.map((p) => (
          <li
            key={p.id}
            className="flex flex-col gap-5 border-line py-6 not-first:border-t md:px-6 md:first:pl-0 md:last:pr-0 md:not-first:border-t-0 md:not-first:border-l"
          >
            <div>
              <h2 className="font-serif text-2xl font-light">{p.name}</h2>
              <p className="mt-2">
                <span className="font-serif text-3xl font-light">{formatPrice(p.price_usd)}</span>
                {p.price_usd > 0 && <span className="ml-2 text-xs text-muted">a month before tax</span>}
              </p>
            </div>
            <Features plan={p} />
            <div className="mt-auto">
              <PlanAction plan={p} me={me} />
            </div>
          </li>
        ))}
      </ul>
      <ul className="mt-8 max-w-2xl list-disc space-y-2 pl-5 text-sm leading-relaxed text-muted">
        <li>Claims reset on the 1st of each month (UTC). Unused claims do not carry over.</li>
        <li>A claim answered from a recent result counts like any other. A claim that couldn't be checked does not count.</li>
        <li>API keys use the claims of your account.</li>
        <li>
          Payment is handled by Paddle, which adds tax where it applies. You can cancel at any time on{" "}
          <Link to="/account" className={link}>
            your account page
          </Link>{" "}
          and keep the plan until the paid period ends.
        </li>
      </ul>
    </>
  );
}

function FreeAccount({ plan, me }: { plan: Plan; me: Me | null }) {
  return (
    <div className="max-w-md">
      <h1 className={title}>A free account</h1>
      <p className="mt-4 text-base text-muted">{UNIT}</p>
      <div className="mt-8 border-b border-line">
        <Features plan={plan} />
      </div>
      <p className="mt-4 text-sm leading-relaxed text-muted">
        You also get a list of your checks. Claims reset on the 1st of each month (UTC).
      </p>
      <Link to={me ? "/account" : "/signup"} className={`${button} mt-6`}>
        {me ? "Your account" : "Create a free account"}
      </Link>
    </div>
  );
}

function PricingPage() {
  const { me } = useSite();
  const { data, error, reload } = useLoad(api.plans);
  return (
    <section>
      <p className="eyebrow text-accent">Pricing</p>
      {error && (
        <div className="mt-6">
          <LoadError text={error} onRetry={reload} />
        </div>
      )}
      {!data && !error && <p className="mt-6 text-sm text-muted">Loading…</p>}
      {data &&
        (data.billing ? (
          <PaidPlans plans={data.plans} me={me} />
        ) : (
          data.plans[0] && <FreeAccount plan={data.plans[0]} me={me} />
        ))}
    </section>
  );
}

export default function Pricing() {
  useTitle("Pricing");
  return (
    <AccountsOnly publicPage>
      <PricingPage />
    </AccountsOnly>
  );
}
