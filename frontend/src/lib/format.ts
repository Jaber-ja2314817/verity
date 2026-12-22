import { claimState, juryOutcome, skipInfo } from "./claims";
import { VERDICT } from "./verdict";
import type { CheckRecord } from "../types";

const DASH = "—";

export function formatCost(v: number | null | undefined): string {
  if (v === null || v === undefined || !Number.isFinite(v)) return DASH;
  if (v === 0) return "$0";
  if (v < 0.0001) return "<$0.0001";
  if (v < 0.01) return `$${v.toFixed(4)}`;
  if (v < 1) return `$${v.toFixed(3)}`;
  return `$${v.toFixed(2)}`;
}

export function formatTokens(n: number | null | undefined): string {
  if (n === null || n === undefined || !Number.isFinite(n)) return DASH;
  return Math.round(n).toLocaleString("en-US");
}

export function formatSeconds(s: number | null | undefined): string {
  if (s === null || s === undefined || !Number.isFinite(s)) return DASH;
  if (s < 60) return `${s < 10 ? s.toFixed(1) : Math.round(s)} s`;
  const m = Math.floor(s / 60);
  const rest = Math.round(s - m * 60);
  return rest ? `${m} min ${rest} s` : `${m} min`;
}

export function formatDate(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  return d.toLocaleString("en-US", {
    month: "short",
    day: "numeric",
    year: "numeric",
    hour: "numeric",
    minute: "2-digit",
  });
}

/** "nvidia/Nemotron-3-Ultra-550b-a55b" -> "Nemotron-3-Ultra-550b-a55b" */
export function shortModel(model: string): string {
  return model.replace(/^nvidia\//i, "");
}

/** "January 1, 2027". `utc` for moments defined in UTC, like the monthly reset. */
export function formatDay(iso: string, utc = false): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  return d.toLocaleDateString("en-US", {
    month: "long",
    day: "numeric",
    year: "numeric",
    ...(utc && { timeZone: "UTC" }),
  });
}

/** "412" seconds -> "about 7 minutes". */
export function formatWait(seconds: number): string {
  if (seconds < 90) return `${seconds} second${seconds === 1 ? "" : "s"}`;
  const mins = Math.ceil(seconds / 60);
  if (mins < 90) return `about ${mins} minutes`;
  const hours = Math.ceil(mins / 60);
  return hours < 48 ? `about ${hours} hours` : `about ${Math.ceil(hours / 24)} days`;
}

/** "Please wait 412 seconds" -> "Please wait about 7 minutes" (rate-limit messages). */
export function humanizeWait(message: string): string {
  return message.replace(/\b(\d+) seconds?\b/, (_m, n: string) => formatWait(Number(n)));
}

const PREVIEW_CHARS = 300; // backend input_preview holds only the first 300 characters

/**
 * The full text or URL the user submitted, or null when only a cut-off preview is stored
 * (checks saved before `input` existed keep just the 300-character preview).
 */
export function fullInput(record: CheckRecord): string | null {
  const full = record.input?.trim();
  if (full) return full;
  const preview = record.input_preview.trim();
  return preview && preview.length < PREVIEW_CHARS ? preview : null;
}

const OUTCOME_TEXT = {
  settled: "Decided without a jury vote (not enough usable evidence).",
  agreed: "Both models agreed independently.",
  rechecked: "Both models found too little evidence, so Verity searched again before the final verdict.",
  debated: "The models disagreed; after an extra search the judge model made the final ruling.",
  disagreed: "The models disagreed; the judge model made the final ruling.",
} as const;

/** Plain-text summary for "Copy as text" (chat-friendly). `url` null: only its owner can open it. */
export function checkToText(record: CheckRecord, url: string | null): string {
  const lines: string[] = ["Verity fact-check", ""];
  if (record.claims.length === 0) lines.push("No checkable factual claims found.", "");
  for (const c of [...record.claims].sort((a, b) => a.id - b.id)) {
    const v = c.result.final;
    lines.push(`${c.id}. "${c.text}"`);
    if (claimState(c) === "failed") {
      lines.push("   NOT CHECKED (something went wrong while checking this claim)", "");
      continue;
    }
    lines.push(`   ${VERDICT[v.label].title.toUpperCase()} (confidence ${v.confidence}%)`);
    if (v.explanation) lines.push(`   ${v.explanation}`);
    lines.push(`   ${OUTCOME_TEXT[juryOutcome(c.result)]}`);
    if (c.cached_at) lines.push(`   Checked on ${formatDate(c.cached_at)}.`);
    const cited = c.evidence.filter(
      (e) => e.quote_verified && v.cited_source_ids.includes(e.source.id),
    );
    for (const e of cited) lines.push(`   - ${e.source.domain}: ${e.source.url}`);
    lines.push("");
  }
  if (record.skipped_claims.length) {
    lines.push("Not checked:");
    for (const c of record.skipped_claims) lines.push(`- "${c.text}" (${skipInfo(c, record.claim_limit).reason})`);
    lines.push("");
  }
  if (url) lines.push(`Full result: ${url}`);
  return lines.join("\n").trimEnd();
}
