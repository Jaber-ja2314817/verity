import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { authApi } from "../api";
import AccountsOnly from "../components/AccountsOnly";
import AuthPage from "../components/AuthPage";
import { FormError, PasswordField } from "../components/fields";
import { MIN_PASSWORD, newPasswordProblem } from "../lib/credentials";
import { useSite } from "../lib/site";
import { button, link } from "../lib/ui";
import { useForm } from "../lib/useAction";
import { useLinkToken } from "../lib/useLinkToken";
import { useTitle } from "../lib/useTitle";
import type { LoginNotice } from "./Login";

function ResetForm({ token }: { token: string | null }) {
  const { forgetMe } = useSite();
  const navigate = useNavigate();
  const [password, setPassword] = useState("");
  const form = useForm();

  if (!token)
    return (
      <AuthPage heading="Choose a new password">
        <p className="text-sm text-muted">
          This link is not complete. Open the whole link from the email, or{" "}
          <Link to="/forgot-password" className={link}>
            ask for a new one
          </Link>
          .
        </p>
      </AuthPage>
    );
  return (
    <AuthPage heading="Choose a new password">
      <form
        noValidate
        className="space-y-5"
        onSubmit={(e) =>
          form.submit(e, [{ field: "password", text: newPasswordProblem(password) }], async () => {
            await authApi.reset(token, password);
            forgetMe(); // this device is signed out too
            const notice: LoginNotice = "reset";
            navigate("/login", { replace: true, state: { notice } });
          })
        }
      >
        <PasswordField
          id="password"
          label="New password"
          autoComplete="new-password"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          error={form.problem("password")}
          hint={`At least ${MIN_PASSWORD} characters. This signs you out on every device.`}
        />
        <FormError text={form.error} />
        <button type="submit" disabled={form.busy} className={button}>
          {form.busy ? "Saving…" : "Save password"}
        </button>
      </form>
      {form.error && (
        <p className="mt-6 text-sm">
          <Link to="/forgot-password" className={link}>
            Ask for a new link
          </Link>
        </p>
      )}
    </AuthPage>
  );
}

export default function ResetPassword() {
  useTitle("Choose a new password");
  const token = useLinkToken(); // read here, so the address is cleaned even while the site loads
  return (
    <AccountsOnly publicPage>
      <ResetForm key={token} token={token} />
    </AccountsOnly>
  );
}
