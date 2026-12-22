import { useCallback, useState } from "react";
import { adminApi } from "../api";
import { ownerName, recentMonths } from "../lib/adminUsage";
import { formatCost } from "../lib/format";
import { subtitle } from "../lib/ui";
import { useLoad } from "../lib/useLoad";
import type { AdminKey } from "../types";
import LoadError from "./LoadError";

const MONTHS_LISTED = 12;
const num = (n: number) => n.toLocaleString("en-US");

/** Claims and what they cost us, per customer, for one calendar month. */
export default function AdminUsageTable({ secret, keys }: { secret: string; keys: AdminKey[] }) {
  const [months] = useState(() => recentMonths(MONTHS_LISTED));
  const [month, setMonth] = useState(months[0]);
  const { data, error, reload } = useLoad(useCallback(() => adminApi.usage(secret, month), [secret, month]));
  const shown = data?.month === month ? data : null; // not the month that was selected before
  return (
    <section className="mt-14">
      <div className="flex flex-wrap items-baseline justify-between gap-3">
        <h2 className={subtitle}>Usage by month</h2>
        <label className="text-xs text-muted">
          Month (UTC){" "}
          <select
            value={month}
            onChange={(e) => setMonth(e.target.value)}
            className="ml-1 border border-line bg-frame px-2 py-1.5 text-sm text-ink focus:border-accent focus:outline-none"
          >
            {months.map((m) => (
              <option key={m}>{m}</option>
            ))}
          </select>
        </label>
      </div>
      {error && (
        <div className="mt-4">
          <LoadError text={error} onRetry={reload} />
        </div>
      )}
      {!shown && !error && <p className="mt-4 text-sm text-muted">Loading…</p>}
      {shown?.owners.length === 0 && <p className="mt-4 text-sm text-muted">No checks in this month.</p>}
      {shown && shown.owners.length > 0 && (
        <div className="mt-4 overflow-x-auto">
          <table className="w-full min-w-[32rem] border-collapse text-sm">
            <thead>
              <tr className="eyebrow text-left text-muted">
                <th scope="col" className="py-2 pr-3 font-normal">Who</th>
                <th scope="col" className="py-2 pr-3 text-right font-normal">Claims</th>
                <th scope="col" className="py-2 pr-3 text-right font-normal">Reused</th>
                <th scope="col" className="py-2 text-right font-normal">Our cost</th>
              </tr>
            </thead>
            <tbody className="tabular-nums">
              {shown.owners.map((o) => (
                <tr key={o.owner} className="border-t border-line">
                  <td className="max-w-xs py-2 pr-3 break-words">{ownerName(o.owner, keys)}</td>
                  <td className="py-2 pr-3 text-right">{num(o.claims)}</td>
                  <td className="py-2 pr-3 text-right">{num(o.cached)}</td>
                  <td className="py-2 text-right">{formatCost(o.cost_usd)}</td>
                </tr>
              ))}
            </tbody>
            <tfoot className="tabular-nums">
              <tr className="border-t border-rule/80 font-semibold">
                <td className="py-2 pr-3">Total</td>
                <td className="py-2 pr-3 text-right">{num(shown.claims)}</td>
                <td className="py-2 pr-3 text-right">{num(shown.owners.reduce((sum, o) => sum + o.cached, 0))}</td>
                <td className="py-2 text-right">{formatCost(shown.cost_usd)}</td>
              </tr>
            </tfoot>
          </table>
          <p className="mt-3 text-xs text-muted">
            Reused: claims answered from a recent result, without a new search. Cost: models and search together.
          </p>
        </div>
      )}
    </section>
  );
}
