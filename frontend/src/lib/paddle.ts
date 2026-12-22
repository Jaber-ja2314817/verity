/** Paddle.js, the payment form. Loaded only on /checkout, from Paddle's own server: they do not
 * allow self-hosting it. */
const SCRIPT_URL = "https://cdn.paddle.com/paddle/v2/paddle.js";
const LOAD_TIMEOUT_MS = 20_000;

interface PaddleJs {
  Environment: { set: (environment: "sandbox") => void };
  Initialize: (options: { token: string; eventCallback: (event: { name?: string }) => void }) => void;
  Checkout: { open: (options: { transactionId: string }) => void };
}

declare global {
  interface Window {
    Paddle?: PaddleJs;
  }
}

/** The transaction to pay, from the address our server made: /checkout?_ptxn=txn_... */
export function transactionFrom(params: URLSearchParams): string | null {
  const id = params.get("_ptxn") ?? "";
  return /^txn_[a-z0-9]+$/i.test(id) ? id : null;
}

let loading: Promise<PaddleJs> | null = null;

/** Rejects when the script is blocked or does not arrive; calling again tries again. */
export function loadPaddle(): Promise<PaddleJs> {
  loading ??= new Promise<PaddleJs>((resolve, reject) => {
    const script = document.createElement("script");
    const fail = () => {
      loading = null;
      script.remove();
      reject(new Error("Paddle.js did not load"));
    };
    const timer = setTimeout(fail, LOAD_TIMEOUT_MS);
    script.src = SCRIPT_URL;
    script.async = true;
    script.onerror = () => {
      clearTimeout(timer);
      fail();
    };
    script.onload = () => {
      clearTimeout(timer);
      if (window.Paddle) resolve(window.Paddle);
      else fail();
    };
    document.head.appendChild(script);
  });
  return loading;
}

let initialized = false;
let listener: (event: string) => void = () => undefined;

/** Show the payment form. The first call also sets Paddle up, which opens the transaction in the
 * page's address by itself; later calls (after closing the form) open it again. */
export function openPayment(
  paddle: PaddleJs,
  config: { environment: "sandbox" | "production"; client_token: string },
  transactionId: string,
  onEvent: (event: string) => void,
): void {
  listener = onEvent;
  if (initialized) {
    paddle.Checkout.open({ transactionId });
    return;
  }
  if (config.environment === "sandbox") paddle.Environment.set("sandbox");
  paddle.Initialize({ token: config.client_token, eventCallback: (e) => listener(e.name ?? "") });
  initialized = true;
}
