import { ApiError } from "../api";

/** Go to a payment page. Resolves only later, so the button stays disabled while the browser
 * leaves, but works again if the visitor comes back with the Back button. */
export async function leaveTo(url: string): Promise<void> {
  if (!/^https?:\/\//i.test(url)) throw new ApiError("Verity got a wrong address for the payment page.", 0);
  window.location.assign(url);
  await new Promise((resolve) => setTimeout(resolve, 8_000));
}
