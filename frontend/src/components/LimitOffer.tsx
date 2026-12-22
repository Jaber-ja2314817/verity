import { Link } from "react-router-dom";
import type { Offer } from "../lib/plans";
import { link } from "../lib/ui";

/** Under a refused check: what would give more room. `input` is kept for after signing in. */
export default function LimitOffer({ offer, input }: { offer: Offer | null; input: string }) {
  if (!offer) return null;
  if (offer === "plans")
    return (
      <p className="mt-2 text-xs text-muted">
        <Link to="/pricing" className={link}>
          See plans with more claims
        </Link>
      </p>
    );
  const state = { prefill: input };
  return (
    <p className="mt-2 text-xs leading-relaxed text-muted">
      With an account you have your own limits.{" "}
      <Link to="/login?next=/" state={state} className={link}>
        Sign in
      </Link>{" "}
      or{" "}
      <Link to="/signup?next=/" state={state} className={link}>
        create a free account
      </Link>
      .
    </p>
  );
}
