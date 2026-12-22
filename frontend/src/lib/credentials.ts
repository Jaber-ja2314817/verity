// Mirrors the server's rules so people hear about a problem before sending. The server decides.
export const MIN_PASSWORD = 10;
export const MAX_PASSWORD = 200;

export function emailProblem(email: string): string | null {
  const v = email.trim();
  if (!v) return "Enter your email address.";
  if (!/^[^\s@]+@[^\s@]+$/.test(v)) return "Enter an email address like name@example.com.";
  return null;
}

export function newPasswordProblem(password: string): string | null {
  const length = [...password].length; // characters, not UTF-16 units
  if (length < MIN_PASSWORD) return `Use at least ${MIN_PASSWORD} characters.`;
  if (length > MAX_PASSWORD) return `Use at most ${MAX_PASSWORD} characters.`;
  return null;
}

/** The one-time token of an emailed link: /reset-password#token=... */
export function tokenFromHash(hash: string): string | null {
  return new URLSearchParams(hash.replace(/^#/, "")).get("token") || null;
}

/** A new password signs out devices but does not stop API keys. `where`: how to get to them. */
export function keysNote(active: number, where: string): string | null {
  if (!(active > 0)) return null;
  return active === 1
    ? `1 API key still works. You can revoke it ${where}.`
    : `${active} API keys still work. You can revoke them ${where}.`;
}
