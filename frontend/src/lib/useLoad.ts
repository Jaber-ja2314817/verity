import { useCallback, useEffect, useRef, useState } from "react";
import { friendlyError } from "./errors";

export interface Loaded<T> {
  data: T | null;
  error: string | null;
  reload: () => void;
}

/** Load something when the page opens, and again when `fetcher` changes (keep it stable). */
export function useLoad<T>(fetcher: () => Promise<T>): Loaded<T> {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const latest = useRef(0);
  const reload = useCallback(() => {
    const mine = ++latest.current;
    setError(null);
    fetcher().then(
      (d) => {
        if (mine === latest.current) setData(d);
      },
      (e: unknown) => {
        if (mine === latest.current) setError(friendlyError(e));
      },
    );
  }, [fetcher]);
  useEffect(() => {
    reload();
    return () => {
      latest.current++; // the page is gone or shows something else: drop the answer
    };
  }, [reload]);
  return { data, error, reload };
}
