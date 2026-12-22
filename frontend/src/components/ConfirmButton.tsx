import { useState } from "react";
import { ghost } from "../lib/ui";

/** For actions that can't be undone: the first click only asks for a second one. */
export default function ConfirmButton({
  label,
  confirm,
  disabled,
  onConfirm,
}: {
  label: string;
  confirm: string;
  disabled?: boolean;
  onConfirm: () => void;
}) {
  const [asked, setAsked] = useState(false);
  return (
    <button
      type="button"
      disabled={disabled}
      onBlur={() => setAsked(false)}
      onClick={(e) => {
        if (e.detail > 1) return; // a double click is one decision, not two
        if (asked) onConfirm();
        setAsked(!asked);
      }}
      className={`${ghost} ${asked ? "border-v-false text-v-false" : ""}`}
    >
      <span aria-live="polite">{asked ? confirm : label}</span>
    </button>
  );
}
