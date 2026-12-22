import { formatDate } from "../lib/format";
import { useSite } from "../lib/site";
import { useStartCheck } from "../lib/useStartCheck";
import type { ClaimResult } from "../types";
import LimitOffer from "./LimitOffer";

/** For results that reuse an earlier check: says so and offers to search again. */
export default function CheckAgain({ claims, input }: { claims: ClaimResult[]; input: string | null }) {
  const { me } = useSite();
  const { busy, error, offer, start } = useStartCheck();
  const results = claims.filter((c) => !c.failed);
  const reused = results.filter((c) => c.cached_at);
  if (reused.length === 0) return null;
  const oldest = reused.map((c) => c.cached_at ?? "").sort()[0];
  const which =
    results.length === 1
      ? "This result was"
      : reused.length === results.length
        ? "These results were"
        : `${reused.length} of ${results.length} results ${reused.length === 1 ? "was" : "were"}`;
  return (
    <div className="mb-8 border-l-2 border-line pl-4 text-sm">
      <p className="text-muted">
        {which} reused from a recent check ({reused.length > 1 && "the oldest "}from {formatDate(oldest)}).
      </p>
      {input && (
        <>
          <p className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-2">
            <button
              type="button"
              disabled={busy}
              onClick={() => start(input, { fresh: true })}
              className="rounded-full border border-line bg-surface px-4 py-2 font-medium hover:border-ink disabled:cursor-not-allowed disabled:opacity-60"
            >
              {busy ? "Starting…" : "Check again"}
            </button>
            <span className="text-xs text-muted">
              Searches again for every claim.{me && " This uses your monthly claims again."}
            </span>
          </p>
          {error && (
            <p role="alert" className="mt-2 text-sm text-v-false">
              {error}
            </p>
          )}
          <LimitOffer offer={offer} input={input} />
        </>
      )}
    </div>
  );
}
