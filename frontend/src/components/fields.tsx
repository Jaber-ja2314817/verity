import { useEffect, useRef, useState, type InputHTMLAttributes, type ReactNode } from "react";
import { field } from "../lib/ui";

interface FieldProps extends InputHTMLAttributes<HTMLInputElement> {
  id: string;
  label: string;
  error?: string;
  hint?: ReactNode;
}

/** Ids of the texts that explain a field, for aria-describedby. */
const describedBy = (p: FieldProps) =>
  [p.error && `${p.id}-error`, p.hint && `${p.id}-hint`].filter(Boolean).join(" ") || undefined;

function Frame({ p, children }: { p: FieldProps; children: ReactNode }) {
  return (
    <div>
      <label htmlFor={p.id} className="eyebrow text-muted">
        {p.label}
      </label>
      {children}
      {p.error && (
        <p id={`${p.id}-error`} className="mt-1.5 text-sm text-v-false">
          {p.error}
        </p>
      )}
      {p.hint && (
        <p id={`${p.id}-hint`} className="mt-1.5 text-xs leading-relaxed text-muted">
          {p.hint}
        </p>
      )}
    </div>
  );
}

function inputProps(p: FieldProps) {
  const { label: _l, error, hint: _h, className = "", ...rest } = p;
  return {
    name: p.id,
    ...rest,
    "aria-describedby": describedBy(p),
    "aria-invalid": error ? true : undefined,
    className: `${field} ${error ? "border-v-false" : ""} ${className}`,
  };
}

export function TextField(p: FieldProps) {
  return (
    <Frame p={p}>
      <input {...inputProps(p)} />
    </Frame>
  );
}

export function EmailField(p: Omit<FieldProps, "id" | "label">) {
  return (
    <TextField
      id="email"
      label="Email"
      type="email"
      autoComplete="email"
      autoCapitalize="none"
      spellCheck={false}
      maxLength={254}
      required
      {...p}
    />
  );
}

/** `autoComplete` tells password managers whether to fill in or suggest a password. */
export function PasswordField(p: FieldProps & { autoComplete: "current-password" | "new-password" }) {
  const [shown, setShown] = useState(false);
  return (
    <Frame p={p}>
      <div className="relative">
        <input
          {...inputProps({ ...p, className: "pr-16" })}
          type={shown ? "text" : "password"}
          autoCapitalize="none"
          spellCheck={false}
          required
        />
        <button
          type="button"
          aria-label={shown ? "Hide password" : "Show password"}
          aria-controls={p.id}
          onClick={() => setShown((s) => !s)}
          className="absolute inset-y-0 right-0 px-3 text-xs text-muted hover:text-ink"
        >
          {shown ? "Hide" : "Show"}
        </button>
      </div>
    </Frame>
  );
}

/** The answer to a failed request; takes the focus so it is not missed. */
export function FormError({ text }: { text: string | null }) {
  const ref = useRef<HTMLParagraphElement>(null);
  useEffect(() => {
    if (text) ref.current?.focus();
  }, [text]);
  if (!text) return null;
  return (
    <p ref={ref} role="alert" tabIndex={-1} className="text-sm text-v-false focus:outline-none">
      {text}
    </p>
  );
}
