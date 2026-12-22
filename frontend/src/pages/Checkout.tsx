import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api } from "../api";
import AccountsOnly from "../components/AccountsOnly";
import LoadError from "../components/LoadError";
import { loadPaddle, openPayment, transactionFrom } from "../lib/paddle";
import { button, link, title } from "../lib/ui";
import { useLoad } from "../lib/useLoad";
import { useTitle } from "../lib/useTitle";
import type { PlanList } from "../types";

type State = "loading" | "open" | "closed" | "blocked" | "failed" | "paid";

const TEXT: Record<State, string> = {
  loading: "Opening the payment form…",
  open: "Finish your payment in the form. It is run by Paddle, our payment provider.",
  closed: "You closed the payment form before paying.",
  blocked:
    "The payment form could not be loaded. A content blocker or your network may be blocking cdn.paddle.com. Allow it, then try again.",
  failed: "The payment form reported a problem. Try again, or choose your plan again to start over.",
  paid: "Payment received. Taking you to your account…",
};

function Payment({ config, transactionId }: { config: NonNullable<PlanList["paddle"]>; transactionId: string }) {
  const [state, setState] = useState<State>("loading");
  const attempt = useRef(0);

  const open = useCallback(async () => {
    const mine = ++attempt.current;
    setState("loading");
    let paddle;
    try {
      paddle = await loadPaddle();
    } catch {
      if (mine === attempt.current) setState("blocked");
      return;
    }
    if (mine !== attempt.current) return; // left the page, or a newer attempt
    try {
      openPayment(paddle, config, transactionId, (event) => {
        if (event === "checkout.completed") {
          setState("paid");
          // A full page load also removes Paddle's form. `replace`: Back must not lead here again.
          window.location.replace("/account?paid=1");
        } else if (event === "checkout.loaded") setState("open");
        else if (event === "checkout.error") setState("failed");
        else if (event === "checkout.closed") setState((s) => (s === "paid" || s === "failed" ? s : "closed"));
      });
    } catch {
      setState("failed");
    }
  }, [config, transactionId]);

  useEffect(() => {
    void open();
    return () => {
      attempt.current++;
    };
  }, [open]);

  const bad = state === "blocked" || state === "failed";
  return (
    <>
      <p role={bad ? "alert" : "status"} className={`mt-4 text-sm leading-relaxed ${bad ? "text-v-false" : ""}`}>
        {TEXT[state]}
      </p>
      {(bad || state === "closed") && (
        <div className="mt-6 flex flex-wrap items-center gap-x-6 gap-y-3 text-sm">
          <button type="button" className={button} onClick={open}>
            {state === "closed" ? "Open it again" : "Try again"}
          </button>
          <Link to="/pricing" className={link}>
            Back to plans
          </Link>
        </div>
      )}
    </>
  );
}

function CheckoutPage() {
  const [params] = useSearchParams();
  const [transactionId] = useState(() => transactionFrom(params));
  const { data, error, reload } = useLoad(api.plans);
  if (!transactionId || (data && !data.paddle))
    return (
      <p className="mt-4 text-sm text-muted">
        {data && !data.paddle ? "This site does not take payments." : "There is nothing to pay here."}{" "}
        <Link to="/pricing" className={link}>
          {data && !data.paddle ? "See the free account" : "Choose a plan"}
        </Link>
      </p>
    );
  if (error)
    return (
      <div className="mt-4">
        <LoadError text={error} onRetry={reload} />
      </div>
    );
  if (!data?.paddle)
    return (
      <p role="status" className="mt-4 text-sm text-muted">
        Loading…
      </p>
    );
  return <Payment config={data.paddle} transactionId={transactionId} />;
}

export default function Checkout() {
  useTitle("Payment");
  return (
    <AccountsOnly publicPage>
      <section className="max-w-md">
        <p className="eyebrow text-accent">Account</p>
        <h1 className={title}>Payment</h1>
        <CheckoutPage />
      </section>
    </AccountsOnly>
  );
}
