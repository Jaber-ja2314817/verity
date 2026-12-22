import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { api } from "../api";
import type { Health, Me } from "../types";

/** loading: not known yet, so show neither state; failed: could not be loaded. */
type Status = "loading" | "ready" | "failed";

export interface Site {
  status: Status; // of /api/health: which features this site has
  health: Health | null;
  accounts: boolean;
  billing: boolean;
  email: boolean;
  meStatus: Status;
  me: Me | null; // null: signed out, or not known (see meStatus)
  /** Load the member's data again. Rejects when that fails; the old data then stays. */
  refreshMe: () => Promise<Me | null>;
  /** Forget the member in this tab, after signing out or deleting the account. */
  forgetMe: () => void;
  /** Try again after a failure. */
  reload: () => void;
}

const SiteContext = createContext<Site | null>(null);

/** Loads what the site offers and who is signed in, once for all pages. If either fails, the
 * public pages work as if there were no accounts. */
export function SiteProvider({ children }: { children: ReactNode }) {
  const [status, setStatus] = useState<Status>("loading");
  const [health, setHealth] = useState<Health | null>(null);
  const [meStatus, setMeStatus] = useState<Status>("loading");
  const [me, setMe] = useState<Me | null>(null);
  const latest = useRef(0); // only the newest answer counts: an old one may be from before a sign-out

  const refreshMe = useCallback(async () => {
    const mine = ++latest.current;
    try {
      const answer = await api.me();
      const found = answer.user ? (answer as Me) : null;
      if (mine === latest.current) {
        setMe(found);
        setMeStatus("ready");
      }
      return found;
    } catch (e) {
      if (mine === latest.current) setMeStatus((s) => (s === "ready" ? s : "failed"));
      throw e;
    }
  }, []);

  const forgetMe = useCallback(() => {
    latest.current++;
    setMe(null);
    setMeStatus("ready");
  }, []);

  const loadHealth = useCallback(async () => {
    try {
      setHealth(await api.health());
      setStatus("ready");
    } catch {
      setStatus("failed");
    }
  }, []);

  const reload = useCallback(() => {
    setStatus((s) => (s === "failed" ? "loading" : s));
    setMeStatus((s) => (s === "failed" ? "loading" : s));
    void loadHealth();
    refreshMe().catch(() => undefined);
  }, [loadHealth, refreshMe]);

  useEffect(() => {
    void loadHealth();
    refreshMe().catch(() => undefined);
  }, [loadHealth, refreshMe]);

  const site = useMemo<Site>(
    () => ({
      status,
      health,
      accounts: health?.accounts === true,
      billing: health?.accounts === true && health.billing === true,
      email: health?.email === true,
      meStatus,
      me,
      refreshMe,
      forgetMe,
      reload,
    }),
    [status, health, meStatus, me, refreshMe, forgetMe, reload],
  );
  return <SiteContext.Provider value={site}>{children}</SiteContext.Provider>;
}

/** Load the member's usage again when a page opens: a check may have used claims since. On the
 * first page of a visit it is being loaded anyway. */
export function useFreshMe(): void {
  const { me, refreshMe } = useSite();
  const known = useRef(me !== null);
  useEffect(() => {
    if (known.current) refreshMe().catch(() => undefined);
  }, [refreshMe]);
}

export function useSite(): Site {
  const site = useContext(SiteContext);
  if (!site) throw new Error("useSite needs a SiteProvider");
  return site;
}
