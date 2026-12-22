import { useEffect, useMemo, useState } from "react";
import { Link, Navigate, useLocation, useNavigate, useSearchParams } from "react-router-dom";
import { authApi } from "../api";
import HistorySection from "../components/account/HistorySection";
import KeysSection from "../components/account/KeysSection";
import PlanSection from "../components/account/PlanSection";
import { DeleteSection, PasswordSection } from "../components/account/SecuritySections";
import AccountsOnly from "../components/AccountsOnly";
import AuthPage from "../components/AuthPage";
import { FormError } from "../components/fields";
import { withNext } from "../lib/nextPath";
import { awaitedFrom } from "../lib/plans";
import { useFreshMe, useSite } from "../lib/site";
import { ghost, link, title } from "../lib/ui";
import { useAction } from "../lib/useAction";
import { useActivation, type Activation } from "../lib/useActivation";
import { useTitle } from "../lib/useTitle";
import type { Me } from "../types";

function ActivationNote({ state, planName }: { state: Activation; planName: string }) {
  const text = {
    idle: "",
    waiting: "Payment received. Activating your plan…",
    arrived: `Your ${planName} plan is active. Thank you.`,
    late: "Your payment is still being processed. Reload this page in a few minutes to see your plan. You don't need to pay again.",
  }[state];
  return (
    <div role="status">
      {text && <p className="mb-8 border-l-2 border-accent pl-3 text-sm leading-relaxed">{text}</p>}
    </div>
  );
}

function AccountView({ me, onGone }: { me: Me; onGone: (how: "left" | "deleted" | null) => void }) {
  const { forgetMe } = useSite();
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const awaited = useMemo(() => awaitedFrom(params), [params]);
  const activation = useActivation(awaited);
  const signOut = useAction();

  useEffect(() => {
    // Clean the address, so a reload or bookmark does not announce the payment again.
    if (activation === "arrived") setParams({}, { replace: true });
  }, [activation, setParams]);

  return (
    <>
      <div className="mb-8 flex flex-wrap items-end justify-between gap-x-6 gap-y-4">
        <div className="min-w-0">
          <p className="eyebrow text-accent">Account</p>
          <h1 className={`${title} max-sm:text-2xl [overflow-wrap:anywhere]`}>{me.user.email}</h1>
        </div>
        <button
          type="button"
          disabled={signOut.busy}
          className={ghost}
          onClick={() =>
            signOut.run(async () => {
              await authApi.logout();
              onGone("left"); // before the member is forgotten, or this page would ask to sign in
              forgetMe();
              navigate("/");
            })
          }
        >
          {signOut.busy ? "Signing out…" : "Sign out"}
        </button>
      </div>
      <FormError text={signOut.error} />
      <ActivationNote state={activation} planName={me.plan.name} />
      <PlanSection me={me} settling={activation === "waiting" || activation === "late"} />
      <HistorySection />
      <KeysSection me={me} />
      <PasswordSection me={me} />
      <DeleteSection
        me={me}
        onDeleted={() => {
          onGone("deleted");
          forgetMe();
        }}
      />
    </>
  );
}

function AccountPage() {
  const { me } = useSite();
  const { pathname, search } = useLocation();
  const [gone, setGone] = useState<"left" | "deleted" | null>(null);

  if (gone === "deleted")
    return (
      <AuthPage heading="Your account is deleted">
        <p role="status" className="text-sm text-muted">
          You can still check claims without one.{" "}
          <Link to="/" className={link}>
            Back to Verity
          </Link>
        </p>
      </AuthPage>
    );
  if (gone === "left") return null; // on the way to the home page
  if (!me) return <Navigate to={withNext("/login", pathname + search)} replace />;
  return <AccountView me={me} onGone={setGone} />;
}

export default function Account() {
  useTitle("Your account");
  useFreshMe();
  return (
    <AccountsOnly>
      <AccountPage />
    </AccountsOnly>
  );
}
