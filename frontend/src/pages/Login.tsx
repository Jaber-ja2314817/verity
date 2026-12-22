import { useState } from "react";
import { Link, Navigate, useLocation } from "react-router-dom";
import { authApi } from "../api";
import AccountsOnly from "../components/AccountsOnly";
import AuthPage from "../components/AuthPage";
import { EmailField, FormError, PasswordField } from "../components/fields";
import { emailProblem, keysNote } from "../lib/credentials";
import { withNext } from "../lib/nextPath";
import { useSite } from "../lib/site";
import { button, link } from "../lib/ui";
import { useForm } from "../lib/useAction";
import { useAfterSignIn } from "../lib/useAfterSignIn";
import { useTitle } from "../lib/useTitle";

/** Why another page sent someone here. */
export interface LoginState {
  notice?: "saved" | "ended";
  activeKeys?: number;
}

const NOTICES = {
  saved: "Your password is saved. Sign in with it.",
  ended: "You are no longer signed in on this device. Sign in again to continue.",
};

function LoginForm() {
  const { me, email: canEmail } = useSite();
  const { next, prefill, finish } = useAfterSignIn();
  const { notice, activeKeys = 0 } = (useLocation().state as LoginState | null) ?? {};
  const keys = keysNote(activeKeys, "on your account page");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const form = useForm();
  const carry = prefill ? { prefill } : undefined;

  if (me && !form.busy) return <Navigate to={next} replace state={carry} />;
  return (
    <AuthPage heading="Sign in">
      {notice && NOTICES[notice] && (
        <div role="status" className="mb-6 space-y-1 border-l-2 border-accent pl-3 text-sm leading-relaxed">
          <p>{NOTICES[notice]}</p>
          {keys && <p>{keys}</p>}
        </div>
      )}
      <form
        noValidate
        className="space-y-5"
        onSubmit={(e) =>
          form.submit(
            e,
            [
              { field: "email", text: emailProblem(email) },
              { field: "password", text: password ? null : "Enter your password." },
            ],
            async () => {
              await authApi.login(email.trim(), password);
              await finish();
            },
          )
        }
      >
        <EmailField value={email} onChange={(e) => setEmail(e.target.value)} error={form.problem("email")} />
        <PasswordField
          id="password"
          label="Password"
          autoComplete="current-password"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          error={form.problem("password")}
        />
        <FormError text={form.error} />
        <button type="submit" disabled={form.busy} className={button}>
          {form.busy ? "Signing in…" : "Sign in"}
        </button>
      </form>
      <p className="mt-8 border-t border-line pt-4 text-sm text-muted">
        No account yet?{" "}
        <Link to={withNext("/signup", next)} state={carry} className={`${link} text-ink`}>
          Create one
        </Link>
      </p>
      {canEmail && (
        <p className="mt-2 text-sm text-muted">
          <Link to="/forgot-password" className={link}>
            Forgot password?
          </Link>
        </p>
      )}
    </AuthPage>
  );
}

export default function Login() {
  useTitle("Sign in");
  return (
    <AccountsOnly>
      <LoginForm />
    </AccountsOnly>
  );
}
