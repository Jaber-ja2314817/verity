import { useEffect, useState } from "react";
import { hasArrived, type Awaited } from "./plans";
import { useSite } from "./site";

const POLL_MS = 2_000;
const GIVE_UP_MS = 60_000;

export type Activation = "idle" | "waiting" | "arrived" | "late";

/** After a payment the plan arrives by webhook, normally within seconds: ask until it is there. */
export function useActivation(awaited: Awaited | null): Activation {
  const { refreshMe } = useSite();
  const [state, setState] = useState<Activation>("idle");
  const key = awaited && JSON.stringify(awaited);
  useEffect(() => {
    if (!key) return; // keeps "arrived" on screen once the address is cleaned up
    const target = JSON.parse(key) as Awaited;
    const deadline = Date.now() + GIVE_UP_MS;
    let stopped = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    setState("waiting");
    const ask = async () => {
      const me = await refreshMe().catch(() => null);
      if (stopped) return;
      if (me && hasArrived(me, target)) setState("arrived");
      else if (Date.now() >= deadline) setState("late");
      else timer = setTimeout(ask, POLL_MS);
    };
    void ask();
    return () => {
      stopped = true;
      clearTimeout(timer);
    };
  }, [key, refreshMe]);
  return state;
}
