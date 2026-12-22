const HOME = "/account";
// Going back to one of these after signing in would only show the form again.
const AUTH_PAGES = ["/login", "/signup", "/forgot-password", "/reset-password", "/verify-email"];

/** One leading slash: "//host" and "/\host" are other websites to a browser. */
const isLocal = (path: string) => /^\/(?![/\\])/.test(path);

/**
 * Where to go after signing in, from the ?next= parameter. Anyone can write that link, so only a
 * path on this site is accepted; everything else goes to the account page.
 */
export function safeNext(raw: string | null | undefined): string {
  if (!raw || !isLocal(raw)) return HOME;
  // Parsed the way a browser does, which drops tabs and newlines and resolves dots:
  // "/<tab>/host" and "/.//host" would otherwise turn into another website later.
  let url: URL;
  try {
    url = new URL(raw, "https://verity.invalid");
  } catch {
    return HOME;
  }
  const path = url.pathname + url.search + url.hash;
  if (url.origin !== "https://verity.invalid" || !isLocal(path)) return HOME;
  return AUTH_PAGES.includes(url.pathname.replace(/\/+$/, "")) ? HOME : path;
}

export function withNext(page: "/login" | "/signup", next: string): string {
  return next === HOME ? page : `${page}?next=${encodeURIComponent(next)}`;
}
