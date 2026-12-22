import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { billingApi } from "../api";
import { leaveTo } from "../lib/leave";
import { formatAmount, formatPrice } from "../lib/plans";
import { button, ghost } from "../lib/ui";
import { useAction } from "../lib/useAction";
import type { Plan } from "../types";
import { FormError } from "./fields";

/** First paid plan: go to the payment page, where the price and tax are shown before paying. */
function CheckoutButton({ plan, look }: { plan: Plan; look: string }) {
  const { busy, error, run } = useAction();
  return (
    <div className="space-y-3">
      <button
        type="button"
        disabled={busy}
        className={look}
        onClick={() => run(async () => leaveTo((await billingApi.checkout(plan.id)).url))}
      >
        {busy ? "Opening payment…" : `Choose ${plan.name}`}
      </button>
      <FormError text={error} />
    </div>
  );
}

/** Higher plan: charged at once to the saved card, so show the amount and ask first. */
function UpgradeButton({ plan, look }: { plan: Plan; look: string }) {
  const { busy, error, run } = useAction();
  const [amount, setAmount] = useState<string | null>(null);
  const box = useRef<HTMLDivElement>(null);
  const navigate = useNavigate();
  useEffect(() => {
    if (amount) box.current?.focus();
  }, [amount]);

  const preview = () =>
    run(async () => {
      const p = await billingApi.previewUpgrade(plan.id);
      setAmount(formatAmount(p.amount, p.currency));
    });
  const upgrade = () =>
    run(async () => {
      await billingApi.upgrade(plan.id);
      setAmount(null);
      navigate(`/account?upgraded=${encodeURIComponent(plan.id)}`);
    });

  if (!amount)
    return (
      <div className="space-y-3">
        <button type="button" disabled={busy} className={look} onClick={preview}>
          {busy ? "Getting the price…" : `Upgrade to ${plan.name}`}
        </button>
        <FormError text={error} />
      </div>
    );
  return (
    <div
      ref={box}
      tabIndex={-1}
      role="group"
      aria-label={`Confirm the upgrade to ${plan.name}`}
      className="space-y-3 border border-accent/60 p-4 text-sm focus:outline-none"
    >
      <p>
        Your card is charged <strong>{amount}</strong> now for {plan.name} until your current period ends. After
        that, {plan.name} costs {formatPrice(plan.price_usd)} a month before tax.
      </p>
      <FormError text={error} />
      <div className="flex flex-wrap gap-3">
        <button type="button" disabled={busy} className={button} onClick={upgrade}>
          {busy ? "Upgrading…" : `Pay ${amount} and upgrade`}
        </button>
        <button type="button" disabled={busy} className={ghost} onClick={() => setAmount(null)}>
          Not now
        </button>
      </div>
    </div>
  );
}

/** `look`: classes of the button, for a page where it is not the main one. */
export default function PlanButton({
  plan,
  move,
  look = button,
}: {
  plan: Plan;
  move: "checkout" | "upgrade";
  look?: string;
}) {
  return move === "checkout" ? <CheckoutButton plan={plan} look={look} /> : <UpgradeButton plan={plan} look={look} />;
}
