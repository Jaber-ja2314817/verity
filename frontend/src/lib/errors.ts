import { ApiError } from "../api";
import { formatWait, humanizeWait } from "./format";

/** What to tell people about a failed request. */
export function friendlyError(e: unknown): string {
  if (!(e instanceof ApiError)) return "Something went wrong. Please try again.";
  if (e.status !== 429) return e.message;
  // Most limit messages say when to come back; add it to those that do not.
  const message = humanizeWait(e.message);
  if (e.retryAfter === undefined || /\d|again|reset/i.test(message)) return message;
  return `${message} Try again in ${formatWait(e.retryAfter)}.`;
}
