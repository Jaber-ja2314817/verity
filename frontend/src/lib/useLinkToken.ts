import { useEffect, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { tokenFromHash } from "./credentials";

/** The one-time token of an emailed link. It is taken out of the address bar at once, so it does
 * not stay in the browser history or end up in a shared link. */
export function useLinkToken(): string | null {
  const { hash, pathname } = useLocation();
  const navigate = useNavigate();
  const [token, setToken] = useState(() => tokenFromHash(hash));
  useEffect(() => {
    if (!hash) return;
    setToken(tokenFromHash(hash)); // a second link opened in the same tab
    navigate(pathname, { replace: true });
  }, [hash, pathname, navigate]);
  return token;
}
