import { useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { ApiError } from "../api";
import { detectMode } from "../components/InputBox";
import type { CheckRequest } from "../types";
import { friendlyError } from "./errors";
import { startCheck } from "./liveChecks";
import { refusalOffer, type Offer } from "./plans";
import { useSite } from "./site";

interface State {
  busy: boolean;
  error: string | null;
  offer: Offer | null; // what could help when a limit was reached
}

const IDLE: State = { busy: false, error: null, offer: null };

/** Start a check of a text or link and open its page. */
export function useStartCheck() {
  const { accounts, billing, me, refreshMe } = useSite();
  const navigate = useNavigate();
  const [state, setState] = useState<State>(IDLE);
  const running = useRef(false);

  async function start(input: string, options: Pick<CheckRequest, "mode" | "fresh"> = {}) {
    if (running.current) return;
    running.current = true;
    setState({ ...IDLE, busy: true });
    try {
      const id = await startCheck({ ...(detectMode(input) === "url" ? { url: input } : { text: input }), ...options });
      navigate(`/c/${id}`);
    } catch (e) {
      // The offer depends on what is left now, which other tabs or API keys may have used.
      const limited = accounts && e instanceof ApiError && e.status === 429;
      const now = limited ? await refreshMe().catch(() => me) : me;
      setState({ busy: false, error: friendlyError(e), offer: refusalOffer(e, { accounts, billing, me: now }) });
    }
    running.current = false;
  }

  return { ...state, start, clear: () => setState(IDLE) };
}
