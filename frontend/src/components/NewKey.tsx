import { useState } from "react";
import { copy } from "../lib/clipboard";
import { ghost } from "../lib/ui";

/** A key that was just created: the only time its full text exists on screen. */
export default function NewKey({ name, value, onDone }: { name: string; value: string; onDone: () => void }) {
  const [copied, setCopied] = useState<boolean | null>(null);
  return (
    <div role="status" className="border border-accent/60 bg-surface p-4">
      <p className="text-sm break-words">
        <strong>Key created for “{name}”.</strong> Copy it now. It is shown only once and cannot be recovered.
      </p>
      <div className="mt-3 flex flex-wrap items-center gap-3">
        <code className="break-all bg-frame px-3 py-2 font-mono text-xs">{value}</code>
        <button type="button" className={ghost} onClick={async () => setCopied(await copy(value))}>
          {copied === null ? "Copy key" : copied ? "Copied" : "Copy failed: select it by hand"}
        </button>
        <button type="button" className={ghost} onClick={onDone}>
          I saved it
        </button>
      </div>
    </div>
  );
}
