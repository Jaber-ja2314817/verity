import { Link } from "react-router-dom";
import JuryStatus from "./JuryStatus";
import SourceList from "./SourceList";
import VerdictBadge, { FailedBadge } from "./VerdictBadge";
import { claimState, confidenceLevel, type JuryModels } from "../lib/claims";
import { outletCount } from "../lib/evidence";
import { formatDate } from "../lib/format";
import { VERDICT } from "../lib/verdict";
import type { ClaimProgress } from "../lib/useCheck";
import type { ClaimResult, Label, Verdict } from "../types";

const RUNNING_TEXT: Record<string, string> = {
  planning: "Planning searches…",
  searching: "Searching the web…",
  assessing: "Reading sources and checking quotes…",
  jury: "Two models are deciding independently…",
  debating: "The models disagreed. Searching for more evidence…",
  done: "Finishing…",
};

function ConfidenceBar({ value, label }: { value: number; label: Label }) {
  const v = Math.max(0, Math.min(100, Math.round(value)));
  const level = confidenceLevel(v);
  return (
    <div className="flex items-center gap-3">
      <div
        role="meter"
        aria-label="Confidence"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={v}
        aria-valuetext={`${v}% (${level})`}
        className="h-1.5 w-full max-w-48 overflow-hidden rounded-full bg-line"
      >
        <div className={`h-full rounded-full bg-current ${VERDICT[label].text}`} style={{ width: `${v}%` }} />
      </div>
      <span className="shrink-0 text-xs text-muted">
        {v}% confidence · {level}
      </span>
    </div>
  );
}

/** UNVERIFIED is "we couldn't tell", not "false". Say so, and show what would settle it. */
function UnverifiedNote({ verdict }: { verdict: Verdict }) {
  const queries = verdict.missing_evidence_queries.filter((q) => q.trim());
  return (
    <div className="rounded-xl border border-v-unverified/30 bg-v-unverified-bg px-4 py-3 text-sm">
      <p>
        <span className="font-medium">Unverified is not the same as false.</span>{" "}
        <span className="text-muted">
          Verity couldn't find enough reliable, verified evidence to call this either way.
        </span>
      </p>
      {queries.length > 0 && (
        <div className="mt-2">
          <p className="text-xs text-muted">Searches that could settle it:</p>
          <ul className="mt-1 space-y-0.5">
            {queries.map((q) => (
              <li key={q} className="font-mono text-xs break-words">
                “{q}”
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

/** A claim whose full result has not arrived yet. */
export function ClaimSkeleton({ claim }: { claim: ClaimProgress }) {
  if (claim.failed)
    return (
      <article className="rounded-2xl border border-dashed border-line p-5 sm:p-6">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <p className="font-mono text-xs text-muted">Claim {claim.id}</p>
          <FailedBadge />
        </div>
        <h2 className="mt-2 font-serif text-lg leading-snug sm:text-xl">{claim.text || "…"}</h2>
        <p className="mt-4 text-sm text-muted">Something went wrong while checking this claim. It has no verdict.</p>
      </article>
    );
  return (
    <article className="rounded-2xl border border-line bg-surface p-5 sm:p-6" aria-busy="true">
      <p className="mb-1 font-mono text-xs text-muted">Claim {claim.id}</p>
      <h2 className="font-serif text-lg leading-snug sm:text-xl">{claim.text || "…"}</h2>
      <div className="mt-4 flex items-center gap-2 text-sm text-muted">
        <span className="h-2 w-2 shrink-0 animate-pulse rounded-full bg-accent motion-reduce:animate-none" />
        {claim.stage === "debating" && claim.rechecked
          ? "Both models found too little evidence. Searching again…"
          : RUNNING_TEXT[claim.stage]}
      </div>
      <div className="mt-4 space-y-2" aria-hidden>
        <div className="h-3 w-3/4 animate-pulse rounded bg-line motion-reduce:animate-none" />
        <div className="h-3 w-1/2 animate-pulse rounded bg-line motion-reduce:animate-none" />
      </div>
    </article>
  );
}

const ROUTE_LABEL = { news: "News search", mixed: "News and web search" } as const;

/** Shown only when news search was used (older checks and web-only checks have nothing to add). */
function SearchNote({ claim }: { claim: ClaimResult }) {
  if (claim.search !== "news" && claim.search !== "mixed") return null;
  const n = outletCount(claim.evidence);
  return (
    <p className="mt-3 text-xs text-muted">
      {ROUTE_LABEL[claim.search]}
      {n > 0 && ` · ${n} independent ${n === 1 ? "outlet" : "outlets"} with a verified quote`}
    </p>
  );
}

/** Checking this claim failed: there is no verdict, evidence or jury to show. */
function FailedClaim({ claim }: { claim: ClaimResult }) {
  return (
    <article
      id={`claim-${claim.id}`}
      aria-labelledby={`claim-${claim.id}-text`}
      className="scroll-mt-6 rounded-2xl border border-dashed border-line p-5 sm:p-6"
    >
      <div className="flex flex-wrap items-start justify-between gap-3">
        <p className="font-mono text-xs text-muted">Claim {claim.id}</p>
        <FailedBadge />
      </div>
      <h2 id={`claim-${claim.id}-text`} className="mt-2 font-serif text-lg leading-snug sm:text-xl">
        {claim.text}
      </h2>
      <p className="mt-4 text-sm leading-relaxed text-muted">
        Something went wrong while checking this claim, so there is no verdict. That says nothing about whether
        it is true. It was not counted as a checked claim.
      </p>
      <Link
        to="/"
        state={{ prefill: claim.text }}
        className="mt-3 inline-block text-xs font-medium text-accent-ink underline decoration-accent/40 underline-offset-4 hover:decoration-accent"
      >
        Try this claim again →
      </Link>
    </article>
  );
}

export default function ClaimCard({ claim, models }: { claim: ClaimResult; models?: JuryModels }) {
  if (claimState(claim) === "failed") return <FailedClaim claim={claim} />;
  const v = claim.result.final;
  return (
    <article
      id={`claim-${claim.id}`}
      aria-labelledby={`claim-${claim.id}-text`}
      className="scroll-mt-6 rounded-2xl border border-line bg-surface p-5 sm:p-6"
    >
      <div className="flex flex-wrap items-start justify-between gap-3">
        <p className="font-mono text-xs text-muted">Claim {claim.id}</p>
        <VerdictBadge label={v.label} />
      </div>
      <h2 id={`claim-${claim.id}-text`} className="mt-2 font-serif text-lg leading-snug sm:text-xl">
        {claim.text}
      </h2>
      {claim.cached_at && (
        <p className="mt-2 text-xs text-muted">
          Checked on <time dateTime={claim.cached_at}>{formatDate(claim.cached_at)}</time>
        </p>
      )}
      <div className="mt-4">
        {v.label === "UNVERIFIED" ? <UnverifiedNote verdict={v} /> : <ConfidenceBar value={v.confidence} label={v.label} />}
      </div>
      <p className="mt-4 leading-relaxed">{v.explanation}</p>
      <SearchNote claim={claim} />
      <div className="mt-5">
        <JuryStatus result={claim.result} models={models} />
      </div>
      <div className="mt-6 border-t border-line pt-5">
        <SourceList evidence={claim.evidence} cited={v.cited_source_ids} label={v.label} />
      </div>
    </article>
  );
}
