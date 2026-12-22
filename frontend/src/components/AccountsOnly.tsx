import type { ReactNode } from "react";
import { useSite } from "../lib/site";
import { ghost, title } from "../lib/ui";

/** For pages that need accounts: says so when this site has none, instead of showing a form that
 * cannot work. `publicPage`: works even when it is not known who is signed in. */
export default function AccountsOnly({
  children,
  publicPage = false,
}: {
  children: ReactNode;
  publicPage?: boolean;
}) {
  const site = useSite();
  if (site.status === "loading" || (site.accounts && site.meStatus === "loading"))
    return (
      <p role="status" className="text-sm text-muted">
        Loading…
      </p>
    );
  if (site.status === "failed" || (site.accounts && !publicPage && site.meStatus === "failed"))
    return (
      <section className="max-w-md">
        <h1 className={title}>This page couldn't load</h1>
        <p role="alert" className="mt-4 text-sm text-muted">
          Verity did not answer as it should, or your connection is down. Try again in a moment.
        </p>
        <button type="button" onClick={site.reload} className={`${ghost} mt-4`}>
          Try again
        </button>
      </section>
    );
  if (!site.accounts)
    return (
      <section className="max-w-md">
        <h1 className={title}>Accounts are not available on this site</h1>
        <p className="mt-4 text-sm text-muted">You can check claims without one.</p>
      </section>
    );
  return children;
}
