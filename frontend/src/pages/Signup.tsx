import { useState } from "react";
import { Link, Navigate } from "react-router-dom";
import { authApi } from "../api";
import AccountsOnly from "../components/AccountsOnly";
import AuthPage from "../components/AuthPage";
import { EmailField, FormError, PasswordField } from "../components/fields";
import { emailProblem, MIN_PASSWORD, newPasswordProblem } from "../lib/credentials";
import { withNext } from "../lib/nextPath";
import { useSite } from "../lib/site";
import { button, link } from "../lib/ui";
import { useForm } from "../lib/useAction";
import { useAfterSignIn } from "../lib/useAfterSignIn";
import { useTitle } from "../lib/useTitle";

function CheckEmail({ email }: { email: string }) {
  return (
    <AuthPage heading="Check your email">
      <div role="status" className="space-y-3 text-sm leading-relaxed">
        <p className="break-words">
          We are sending a confirmation link to <strong>{email}</strong>. Open it to confirm your address, then
          sign in.
        </p>
        <p className="text-muted">
          Nothing after a few minutes? Look in the spam folder. If you already have an account with this
          address, sign in or reset your password instead.
        </p>
      </div>
      <p className="mt-6 flex flex-wrap gap-x-6 gap-y-2 text-sm">
        <Link to="/login" className={link}>
          Sign in
        </Link>
        <Link to="/forgot-password" className={link}>
          Reset password
        </Link>
      </p>
    </AuthPage>
  );
}

function SignupForm() {
  const { me, email: canEmail } = useSite();
  const { next, prefill, finish } = useAfterSignIn();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [sentTo, setSentTo] = useState<string | null>(null);
  const form = useForm();
  const carry = prefill ? { prefill } : undefined;

  if (sentTo) return <CheckEmail email={sentTo} />;
  if (me && !form.busy) return <Navigate to={next} replace state={carry} />;
  return (
    <AuthPage heading="Create an account">
      <p className="mb-6 text-sm leading-relaxed text-muted">
        An account is free. It gives you your own monthly claims and a list of your checks.{" "}
        <Link to="/pricing" className={link}>
          What is included
        </Link>
      </p>
      <form
        noValidate
        className="space-y-5"
        onSubmit={(e) =>
          form.submit(
            e,
            [
              { field: "email", text: emailProblem(email) },
              { field: "password", text: newPasswordProblem(password) },
            ],
            async () => {
              const { status } = await authApi.signup(email.trim(), password);
              if (status === "check_email") setSentTo(email.trim());
              else await finish();
            },
          )
        }
      >
        <EmailField value={email} onChange={(e) => setEmail(e.target.value)} error={form.problem("email")} />
        <PasswordField
          id="password"
          label="Password"
          autoComplete="new-password"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          error={form.problem("password")}
          hint={
            canEmail
              ? `At least ${MIN_PASSWORD} characters.`
              : `At least ${MIN_PASSWORD} characters. Keep it safe: this site does not send email, so a forgotten password can't be reset.`
          }
        />
        <FormError text={form.error} />
        <button type="submit" disabled={form.busy} className={button}>
          {form.busy ? "Creating…" : "Create account"}
        </button>
      </form>
      <p className="mt-8 border-t border-line pt-4 text-sm text-muted">
        Already have an account?{" "}
        <Link to={withNext("/login", next)} state={carry} className={`${link} text-ink`}>
          Sign in
        </Link>
      </p>
    </AuthPage>
  );
}

export default function Signup() {
  useTitle("Create an account");
  return (
    <AccountsOnly>
      <SignupForm />
    </AccountsOnly>
  );
}
