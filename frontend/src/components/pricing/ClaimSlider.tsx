import { useId, type CSSProperties } from "react";
import { cheapestFit, claimStops, claimsText, fitText, num } from "../../lib/plans";
import { subtitle } from "../../lib/ui";
import type { Plan } from "../../types";

/** Asks how many claims someone checks in a month and says which plan is enough. On a wide screen
 * each part of the slider is above the column of its plan. */
export default function ClaimSlider({
  plans,
  claims,
  onChange,
}: {
  plans: Plan[];
  claims: number;
  onChange: (claims: number) => void;
}) {
  const id = useId();
  const stops = claimStops(plans);
  const at = stops.indexOf(claims);
  const fit = cheapestFit(plans, claims);
  const answer = fitText(plans, claims);
  return (
    <div>
      <label htmlFor={id} className={subtitle}>
        How many claims do you check in a month?
      </label>
      {/* The answer has its own line on a phone: if it wrapped, the slider would move under the finger. */}
      <div className="mt-4 items-baseline gap-x-5 max-sm:space-y-1 sm:flex">
        <p className="font-serif text-4xl font-light tracking-tight tabular-nums">{claimsText(plans, claims)}</p>
        <p className="text-sm">{answer}</p>
      </div>
      <input
        id={id}
        type="range"
        min={0}
        max={stops.length - 1}
        step={1}
        value={at}
        onChange={(e) => onChange(stops[Number(e.target.value)])}
        aria-valuetext={`${claimsText(plans, claims)} claims a month. ${answer}`}
        className="slider mt-3"
        style={{ "--at": `${(at / (stops.length - 1)) * 100}%` } as CSSProperties}
      />
      <ol aria-hidden className="grid auto-cols-fr grid-flow-col text-xs tabular-nums max-lg:mb-6">
        {plans.map((p) => (
          <li key={p.id} className={`pb-3 transition-colors lg:px-5 ${p.id === fit?.id ? "text-accent" : "text-muted"}`}>
            <span className="block lg:hidden">{p.name}</span>
            up to {num(p.monthly_claims)}
          </li>
        ))}
      </ol>
    </div>
  );
}
