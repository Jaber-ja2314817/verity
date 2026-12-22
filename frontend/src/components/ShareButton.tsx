import { useEffect, useState } from "react";
import { copy } from "../lib/clipboard";
import { checkToText } from "../lib/format";
import type { CheckRecord } from "../types";

/** Copy the link or the text of a result. A check made with an API key has no link to share: it
 * opens only for the account that owns the key. */
export default function ShareButton({ record }: { record: CheckRecord }) {
  const [status, setStatus] = useState<string | null>(null);
  useEffect(() => {
    if (!status) return;
    const t = setTimeout(() => setStatus(null), 2000);
    return () => clearTimeout(t);
  }, [status]);

  const url = record.api_key_id ? null : window.location.origin + window.location.pathname; // no #claim-N anchor
  const btn =
    "inline-flex items-center gap-2 rounded-full border border-line bg-surface px-4 py-2 text-sm font-medium hover:border-ink";
  return (
    <div className="flex flex-wrap items-center gap-2">
      {url && (
        <button
          type="button"
          className={btn}
          onClick={async () => setStatus((await copy(url)) ? "Link copied" : "Copy failed")}
        >
          <svg viewBox="0 0 16 16" className="h-4 w-4" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden>
            <path d="M6.5 9.5l3-3M7 4.5l1-1a2.8 2.8 0 014 4l-1 1M9 11.5l-1 1a2.8 2.8 0 01-4-4l1-1" strokeLinecap="round" />
          </svg>
          Share link
        </button>
      )}
      <button
        type="button"
        className={btn}
        onClick={async () =>
          setStatus((await copy(checkToText(record, url))) ? "Result copied as text" : "Copy failed")
        }
      >
        Copy as text
      </button>
      <span
        role="status"
        aria-live="polite"
        className={`text-sm ${status === "Copy failed" ? "text-v-false" : "text-accent-ink"}`}
      >
        {status}
      </span>
    </div>
  );
}
