import { useState } from "react";
import { Link } from "react-router-dom";
import { authApi } from "../api";
import AccountsOnly from "../components/AccountsOnly";
import AuthPage from "../components/AuthPage";
import { EmailField, FormError } from "../components/fields";
import { emailProblem } from "../lib/credentials";
import { useSite } from "../lib/site";
import { button, link } from "../lib/ui";
import { useForm } from "../lib/useAction";
import { useTitle } from "../lib/useTitle";

function ForgotForm() {
  const { email: canEmail } = useSite();
  const [email, setEmail] = useState("");
  const [sentTo, setSentTo] = useState<string | null>(null);
  const form = useForm();

  if (!canEmail)
    return (
      <AuthPage heading="Forgot password">
        <p className="text-sm text-muted">
          This site does not send email, so a forgotten password can't be reset.
        </p>
      </AuthPage>
    );
  if (sentTo)
    return (
      <AuthPage heading="Check your email" answer>
        <p className="text-sm leading-relaxed [overflow-wrap:anywhere]">
          If there is an account for <strong>{sentTo}</strong>, an email with a link to choose a new password is on its way.
          Nothing after a few minutes? Look in the spam folder.
        </p>
        <p className="mt-6 text-sm">
          <Link to="/login" className={link}>
            Back to sign in
          </Link>
        </p>
      </AuthPage>
    );
  return (
    <AuthPage heading="Forgot password">
      <p className="mb-6 text-sm text-muted">Enter your email address and we will send you a link.</p>
      <form
        noValidate
        className="space-y-5"
        onSubmit={(e) =>
          form.submit(e, [{ field: "email", text: emailProblem(email) }], async () => {
            await authApi.forgot(email.trim());
            setSentTo(email.trim());
          })
        }
      >
        <EmailField value={email} onChange={(e) => setEmail(e.target.value)} error={form.problem("email")} />
        <FormError text={form.error} />
        <button type="submit" disabled={form.busy} className={button}>
          {form.busy ? "Sending…" : "Send link"}
        </button>
      </form>
      <p className="mt-8 border-t border-line pt-4 text-sm">
        <Link to="/login" className={link}>
          Back to sign in
        </Link>
      </p>
    </AuthPage>
  );
}

export default function ForgotPassword() {
  useTitle("Forgot password");
  return (
    <AccountsOnly publicPage>
      <ForgotForm />
    </AccountsOnly>
  );
}
