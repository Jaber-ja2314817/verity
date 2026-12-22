import { Link } from "react-router-dom";
import { accountApi } from "../../api";
import { formatDate } from "../../lib/format";
import { link } from "../../lib/ui";
import { useLoad } from "../../lib/useLoad";
import type { HistoryItem } from "../../types";
import LoadError from "../LoadError";
import VerdictBadge from "../VerdictBadge";
import Section from "./Section";

const MAX_LISTED = 50; // the server sends at most this many

function Outcome({ item }: { item: HistoryItem }) {
  if (item.status === "error") return <span className="text-xs text-v-false">Didn't finish</span>;
  if (item.status !== "done") return <span className="text-xs text-muted">Still running</span>;
  if (item.labels.length === 0) return <span className="text-xs text-muted">No claims found</span>;
  return item.labels.map((label, i) => <VerdictBadge key={i} label={label} size="sm" />);
}

export default function HistorySection() {
  const { data, error, reload } = useLoad(accountApi.checks);
  return (
    <Section title="Your checks">
      {error && <LoadError text={error} onRetry={reload} />}
      {!data && !error && <p className="text-sm text-muted">Loading…</p>}
      {data?.length === 0 && (
        <p className="text-sm text-muted">
          No checks yet.{" "}
          <Link to="/" className={link}>
            Check a claim
          </Link>
        </p>
      )}
      {data && data.length > 0 && (
        <>
          <ul>
            {data.map((item) => (
              <li key={item.id} className="border-b border-line py-3 first:pt-0">
                <Link
                  to={`/c/${encodeURIComponent(item.id)}`}
                  className="line-clamp-2 font-serif text-[15px] leading-snug [overflow-wrap:anywhere] hover:text-accent"
                >
                  {item.input_preview}
                </Link>
                <div className="mt-2 flex flex-wrap items-center gap-2">
                  <span className="mr-1 text-xs text-muted">{formatDate(item.created_at)}</span>
                  <Outcome item={item} />
                </div>
              </li>
            ))}
          </ul>
          <p className="mt-3 text-xs text-muted">
            {data.length >= MAX_LISTED && `The ${MAX_LISTED} most recent checks. `}
            Anyone who has the link to a check can open it. Checks made with an API key open only for you.
          </p>
        </>
      )}
    </Section>
  );
}
