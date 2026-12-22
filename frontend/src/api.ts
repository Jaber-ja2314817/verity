import type {
  AccountKey,
  AdminKey,
  AdminUsage,
  Benchmark,
  CheckRecord,
  CheckRequest,
  CreatedAccountKey,
  CreatedKey,
  Example,
  Health,
  HistoryItem,
  Me,
  NewKey,
  PasswordSet,
  PlanList,
} from "./types";

/** A failed request. `message` is always safe to show. */
export class ApiError extends Error {
  constructor(
    message: string,
    public status: number, // 0: no answer from the server
    public retryAfter?: number, // seconds
  ) {
    super(message);
  }
}

// Same-origin /api by default (Vite dev proxy locally, Vercel rewrite in production).
// VITE_API_URL points the client at another backend, e.g. http://localhost:8000. Accounts need
// the same origin: the session cookie is not sent anywhere else.
const API_BASE = (import.meta.env.VITE_API_URL ?? "").replace(/\/+$/, "");

const UNREACHABLE = "Can't reach Verity. Check your connection and try again.";
const TROUBLE = "Verity is having trouble right now. Please try again in a moment.";

/** The server puts text for people in `detail`; anything else (a proxy's page) gets our own. */
export function errorFrom(status: number, body: unknown, retryAfter: string | null): ApiError {
  const detail = (body as { detail?: unknown } | null)?.detail;
  const fallback = status >= 500 ? TROUBLE : `Request failed (${status}).`;
  const seconds = Number(retryAfter);
  return new ApiError(
    typeof detail === "string" && detail.trim() ? detail : fallback,
    status,
    Number.isFinite(seconds) && seconds > 0 ? seconds : undefined,
  );
}

async function send(path: string, init?: RequestInit): Promise<Response> {
  let res: Response;
  try {
    res = await fetch(API_BASE + path, { credentials: "same-origin", ...init });
  } catch {
    throw new ApiError(UNREACHABLE, 0);
  }
  if (!res.ok) {
    const body: unknown = await res.json().catch(() => null);
    throw errorFrom(res.status, body, res.headers.get("Retry-After"));
  }
  return res;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await send(path, init);
  try {
    return (await res.json()) as T;
  } catch {
    throw new ApiError(TROUBLE, res.status);
  }
}

/** Options of a request that changes something. The server refuses these without the
 * X-Requested-With header, which another website cannot make a visitor's browser send. */
export function writeInit(
  method: "POST" | "DELETE",
  body?: unknown,
  headers: Record<string, string> = {},
): RequestInit {
  return {
    method,
    headers: {
      "X-Requested-With": "verity",
      ...(body !== undefined && { "Content-Type": "application/json" }),
      ...headers,
    },
    ...(body !== undefined && { body: JSON.stringify(body) }),
  };
}

const post = <T>(path: string, body?: unknown) => request<T>(path, writeInit("POST", body));
/** Personal data: never answer it from the browser's cache. */
const getPrivate = <T>(path: string, headers?: Record<string, string>) =>
  request<T>(path, { cache: "no-store", headers });

export const api = {
  health: () => request<Health>("/api/health"),
  examples: () => request<Example[]>("/api/examples"),
  benchmark: () => request<Benchmark>("/api/benchmark"),
  getCheck: (id: string) => request<CheckRecord>(`/api/checks/${encodeURIComponent(id)}`),
  /** Start a check that runs inside this request; the response is its event stream. */
  startCheck: async (body: CheckRequest, signal?: AbortSignal): Promise<ReadableStream<Uint8Array>> => {
    const init = writeInit("POST", body, { Accept: "text/event-stream" });
    const res = await send("/api/checks/stream", { ...init, signal });
    if (!res.body) throw new ApiError(UNREACHABLE, 0);
    return res.body;
  },
  eventsUrl: (id: string) => `${API_BASE}/api/checks/${encodeURIComponent(id)}/events`,
  plans: () => request<PlanList>("/api/plans"),
  me: () => getPrivate<Me | { user: null }>("/api/me"),
};

export const authApi = {
  /** Without a password on a site that sends email: it is chosen through the emailed link. */
  signup: (email: string, password?: string) =>
    post<{ status: "signed_in" | "check_email" }>("/api/auth/signup", { email, password }),
  login: (email: string, password: string) => post("/api/auth/login", { email, password }),
  logout: () => post("/api/auth/logout"),
  forgot: (email: string) => post("/api/auth/forgot", { email }),
  reset: (token: string, password: string) =>
    post<PasswordSet>("/api/auth/reset", { token, password }),
};

export const accountApi = {
  checks: () => getPrivate<HistoryItem[]>("/api/account/checks"),
  keys: () => getPrivate<AccountKey[]>("/api/account/keys"),
  createKey: (name: string) => post<CreatedAccountKey>("/api/account/keys", { name }),
  revokeKey: (id: string) =>
    request(`/api/account/keys/${encodeURIComponent(id)}`, writeInit("DELETE")),
  changePassword: (current_password: string, new_password: string) =>
    post<PasswordSet>("/api/account/password", { current_password, new_password }),
  deleteAccount: (password: string) => request("/api/account", writeInit("DELETE", { password })),
};

export const billingApi = {
  checkout: (plan: string) => post<{ url: string }>("/api/billing/checkout", { plan }),
  portal: () => post<{ url: string }>("/api/billing/portal"),
  previewUpgrade: (plan: string) =>
    post<{ amount: string; currency: string }>("/api/billing/upgrade/preview", { plan }),
  upgrade: (plan: string) => post("/api/billing/upgrade", { plan }),
};

const adminAuth = (secret: string) => ({ Authorization: `Bearer ${secret}` });

/** Key management. The admin secret is sent per request and never stored by the server's UI. */
export const adminApi = {
  list: (secret: string) => getPrivate<AdminKey[]>("/api/admin/keys", adminAuth(secret)),
  usage: (secret: string, month: string) =>
    getPrivate<AdminUsage>(`/api/admin/usage?month=${encodeURIComponent(month)}`, adminAuth(secret)),
  create: (secret: string, body: NewKey) =>
    request<CreatedKey>("/api/admin/keys", writeInit("POST", body, adminAuth(secret))),
  revoke: (secret: string, id: string) =>
    request(`/api/admin/keys/${encodeURIComponent(id)}`, writeInit("DELETE", undefined, adminAuth(secret))),
};

export const GITHUB_URL = "https://github.com/Jaber-ja2314817/verity";
