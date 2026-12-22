import { ghost } from "../lib/ui";

export default function LoadError({ text, onRetry }: { text: string; onRetry: () => void }) {
  return (
    <div className="flex flex-wrap items-center gap-3">
      <p role="alert" className="text-sm text-v-false">
        {text}
      </p>
      <button type="button" onClick={onRetry} className={ghost}>
        Try again
      </button>
    </div>
  );
}
