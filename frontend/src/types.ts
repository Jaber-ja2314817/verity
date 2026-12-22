// Mirrors backend/app/schemas.py. Keep in sync.
export type Label = "TRUE" | "FALSE" | "MISLEADING" | "UNVERIFIED";
export type Stance = "supports" | "refutes" | "mixed" | "irrelevant";
export type Intent = "neutral" | "support" | "refute" | "context";
export type Reliability = "high" | "medium" | "low" | "unknown";
export type SearchMode = "auto" | "news" | "web";
export type SearchRoute = "web" | "news" | "mixed";
export type CheckStatus = "queued" | "running" | "done" | "error";

export interface ExtractedClaim {
  id: number;
  text: string;
  checkworthy: boolean;
  reason: string;
}

export interface PlannedQuery {
  query: string;
  intent: Intent;
}

export interface Verdict {
  label: Label;
  confidence: number;
  explanation: string;
  cited_source_ids: number[];
  missing_evidence_queries: string[];
}

export interface Source {
  id: number;
  url: string;
  title: string;
  domain: string;
  content: string;
  favicon: string | null;
  published_date?: string | null; // ISO date; missing on checks stored before it existed
  reliability?: Reliability; // domain tier; missing on older checks
}

export interface Evidence {
  source: Source;
  stance: Stance;
  quote: string;
  quote_verified: boolean;
  note: string;
  context?: string; // a second verified quote: what the claim leaves out; "" or missing: none
}

export interface JuryResult {
  draft: Verdict;
  jury: Verdict;
  agreed: boolean;
  debated: boolean; // an extra search round happened
  rechecked?: boolean; // both said UNVERIFIED -> extra search (+ judge ruling if new evidence); missing on older checks
  final: Verdict;
}

export interface ClaimResult {
  id: number;
  text: string;
  queries: PlannedQuery[];
  evidence: Evidence[];
  result: JuryResult;
  search?: SearchRoute; // where the sources came from; missing on older checks
  failed?: boolean; // checking this claim failed: its "verdict" is a placeholder, never show it
  cached_at?: string | null; // the result was reused from an earlier check made at this time
}

export interface TraceEntry {
  step: string;
  model: string;
  input_tokens: number | null;
  output_tokens: number | null;
  latency_s: number;
  cost_usd: number | null;
}

export interface Totals {
  model_calls?: number;
  input_tokens?: number;
  output_tokens?: number;
  search_credits?: number;
  model_cost_usd?: number | null;
  search_cost_usd?: number | null; // missing on older checks: their cost_usd is the models only
  cost_usd?: number | null; // null: the price is not known
  duration_s?: number;
}

export interface CheckRecord {
  id: string;
  created_at: string;
  status: CheckStatus;
  input_type: "text" | "url";
  input_preview: string; // first 300 characters
  input?: string; // full trimmed text or URL; "" (or missing) on checks stored before it existed
  language: string | null;
  claims: ClaimResult[];
  skipped_claims: ExtractedClaim[];
  trace: TraceEntry[];
  totals: Totals;
  error: string | null;
  claim_limit?: number | null; // claims this check could use; missing on older checks
  claims_counted?: number | null; // claims it used once finished
  api_key_id?: string | null; // made with an API key: only the account that owns the key can open it
}

export interface CheckRequest {
  text?: string;
  url?: string;
  mode?: SearchMode; // news search mode; the server ignores it when news search is off
  fresh?: boolean; // ignore recent results and search again
}

export interface Example {
  title: string;
  type: "text" | "url";
  value: string;
}

export interface Health {
  ok: boolean;
  models: { fast: string; judge: string };
  version: string;
  news_search?: boolean; // the server has a news API configured (Auto / News modes)
  news_provider?: "" | "tavily" | "gdelt" | "gnews" | "newsdata";
  accounts?: boolean;
  billing?: boolean;
  email?: boolean; // the server can send email (links to choose a password)
}

// ---- accounts, plans and billing ----
export interface Plan {
  id: string;
  name: string;
  summary: string; // who it is for
  price_usd: number; // per month, before tax
  monthly_claims: number;
  daily_checks: number;
  rate_per_minute: number;
  api_keys: number;
}

export interface PlanList {
  billing: boolean; // false: the paid plans are listed, but none can be bought
  plans: Plan[]; // the free plan first, then dearer and larger ones
  paddle: { environment: "sandbox" | "production"; client_token: string } | null;
}

export interface Usage {
  month: string; // YYYY-MM
  claims_used: number;
  claims_held?: number; // part of claims_used that running checks hold and may give back
  claims_remaining: number;
  claims_reset_at: string;
  checks_today: number;
  checks_remaining_today: number;
}

export interface Subscription {
  status: "active" | "trialing" | "past_due" | "paused" | "canceled";
  plan_id: string;
  period_end: string | null;
  ends_at: string | null; // set: the plan was cancelled and stops on this date
}

/** GET /api/me for someone who is signed in. */
export interface Me {
  user: { email: string; created_at: string };
  plan: Plan;
  largest_plan: boolean; // no plan has more claims
  usage: Usage;
  subscription: Subscription | null;
}

/** The answer to setting a new password. */
export interface PasswordSet {
  active_keys: number; // API keys of the account: a new password does not stop them
}

export interface HistoryItem {
  id: string;
  created_at: string;
  status: CheckStatus;
  input_type: "text" | "url";
  input_preview: string;
  labels: Label[];
}

export interface AccountKey {
  id: string;
  name: string;
  prefix: string;
  created_at: string;
}

export interface CreatedAccountKey extends AccountKey {
  key: string; // the full key; returned once, never again
}

// eval/results/latest.json as it is served. lib/benchmark.ts checks its shape and reads it.
export type Benchmark = Record<string, unknown>;

// Server-Sent Events from GET /api/checks/{id}/events (field `type` is the event name).
// Each connection starts with a snapshot, then replays the check's event history, then goes live.
export type CheckEvent =
  | { type: "snapshot"; record: CheckRecord }
  | { type: "ingest_done"; chars: number; title?: string }
  | { type: "claims_found"; claims: { id: number; text: string }[]; skipped: number; language: string }
  | { type: "queries_planned"; claim_id: number; queries: string[] }
  | { type: "sources_found"; claim_id: number; count: number; domains: string[]; route?: SearchRoute }
  | { type: "evidence_ready"; claim_id: number; verified: number; discarded: number }
  | { type: "verdicts_drafted"; claim_id: number; draft_label: Label; jury_label: Label; agreed: boolean }
  | { type: "debate_started"; claim_id: number; queries: string[] }
  | { type: "recheck_started"; claim_id: number; queries: string[] }
  | { type: "claim_done"; claim_id: number; final: Verdict; agreed: boolean; debated: boolean; rechecked?: boolean; failed?: boolean; cached_at?: string | null }
  | ({ type: "model_call" } & TraceEntry)
  | { type: "done"; totals: Totals }
  | { type: "ping" } // keep-alive, every few seconds
  | { type: "error"; message: string };

// Admin endpoints (/api/admin/keys), used by the /admin page.
export interface AdminKey {
  id: string;
  name: string;
  prefix: string; // first characters of the key, to tell keys apart
  created_at: string;
  revoked_at: string | null;
  rate_per_minute: number;
  daily_quota: number;
  monthly_claims?: number | null; // null: counted, not limited
  user_id?: string | null; // the account it belongs to: the limits here are those of its plan
  used_today?: number; // list only
  claims_this_month?: number; // list only; keys of one account share its count
}

export interface CreatedKey extends AdminKey {
  key: string; // the full key; returned once, never again
}

export interface NewKey {
  name: string;
  rate_per_minute?: number;
  daily_quota?: number;
  monthly_claims?: number;
}

export interface AdminUsage {
  month: string;
  claims: number;
  cost_usd: number;
  owners: { owner: string; claims: number; cached: number; cost_usd: number }[];
}
