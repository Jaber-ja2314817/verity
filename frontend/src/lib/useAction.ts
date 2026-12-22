import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { ApiError } from "../api";
import { friendlyError } from "./errors";
import { useSite } from "./site";

export interface Action {
  busy: boolean;
  error: string | null;
  run: (send: () => Promise<void>) => Promise<void>;
}

/** Runs one request at a time and keeps its error text. */
export function useAction(): Action {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const { refreshMe } = useSite();
  const running = useRef(false); // set at once; `busy` only after the next render
  const run = useCallback(async (send: () => Promise<void>) => {
    if (running.current) return;
    running.current = true;
    setBusy(true);
    setError(null);
    try {
      await send();
    } catch (e) {
      setError(friendlyError(e));
      // What the page shows may be out of date. 401: a wrong password, or the session is over and the
      // account page goes to the sign-in page. 409: for example, a plan was bought in another tab.
      if (e instanceof ApiError && [401, 409].includes(e.status)) refreshMe().catch(() => undefined);
    }
    running.current = false;
    setBusy(false);
  }, [refreshMe]);
  return { busy, error, run };
}

/** A problem found before sending: the id of the field and what to tell. */
export interface Invalid {
  field: string;
  text: string | null; // null: the field is fine
}

export interface Form {
  busy: boolean;
  error: string | null;
  /** The error text of one field, if it is the one with a problem. */
  problem: (field: string) => string | undefined;
  submit: (e: FormEvent, checks: Invalid[], send: () => Promise<void>) => void;
}

/** A form that checks its fields, moves focus to the first problem, then sends. */
export function useForm(): Form {
  const { busy, error, run } = useAction();
  const [invalid, setInvalid] = useState<Invalid | null>(null);
  useEffect(() => {
    if (invalid) document.getElementById(invalid.field)?.focus();
  }, [invalid]);
  return {
    busy,
    error: invalid ? null : error,
    problem: (field) => (invalid?.field === field ? (invalid.text ?? undefined) : undefined),
    submit: (e, checks, send) => {
      e.preventDefault();
      const first = checks.find((c) => c.text !== null);
      setInvalid(first ? { ...first } : null); // a new object, so the focus moves again
      if (!first) void run(send);
    },
  };
}
