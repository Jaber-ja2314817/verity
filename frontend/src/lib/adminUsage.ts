import type { AdminKey } from "../types";

/** The last `n` calendar months in UTC, newest first: ["2026-12", "2026-11", ...]. */
export function recentMonths(n: number, now: Date = new Date()): string[] {
  return Array.from({ length: n }, (_, i) =>
    new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth() - i, 1)).toISOString().slice(0, 7),
  );
}

/** Who a line of the usage report is about: "site", "key:<id>" or "user:<id>". */
export function ownerName(owner: string, keys: AdminKey[]): string {
  if (owner === "site") return "Visitors without an account";
  const [kind, id = ""] = owner.split(/:(.*)/s);
  if (kind === "key") {
    const key = keys.find((k) => k.id === id);
    return key ? `Key “${key.name}”` : `Key ${id}`;
  }
  return kind === "user" ? `Account ${id}` : owner;
}
