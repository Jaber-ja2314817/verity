import { useCallback } from "react";
import { useLocation, useNavigate, useSearchParams } from "react-router-dom";
import { ApiError } from "../api";
import { safeNext } from "./nextPath";
import { useSite } from "./site";

const NO_COOKIE =
  "You signed in, but your browser did not keep the sign-in cookie. Allow cookies for this site and try again.";

/** Where a sign-in page sends people, and the step that takes them there. */
export function useAfterSignIn() {
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const { refreshMe } = useSite();
  const next = safeNext(params.get("next"));
  // Text typed on the home page travels along, so nobody has to type it again.
  const prefill = (useLocation().state as { prefill?: string } | null)?.prefill;
  const finish = useCallback(async () => {
    if (!(await refreshMe())) throw new ApiError(NO_COOKIE, 0);
    navigate(next, { replace: true, state: prefill ? { prefill } : undefined });
  }, [refreshMe, navigate, next, prefill]);
  return { next, prefill, finish };
}
