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
import type { LoginState } from "./Login";

const HEADING = "Choose a password";

/** New accounts and forgotten passwords both end up here, so offer both ways to a new link. */
function NewLink() {
  return (
    <p className="text-sm leading-relaxed text-muted">
      Need a new link?{" "}
      <Link to="/signup" className={link}>
        Sign up again
      </Link>{" "}
      if you are new here, or{" "}
      <Link to="/forgot-password" className={link}>
        reset your password
      </Link>{" "}
      if you had one before.
    </p>
  );
}

function PasswordForm({ token }: { token: string | null }) {
  const { forgetMe } = useSite();
  const navigate = useNavigate();
  const [password, setPassword] = useState("");
  const form = useForm();

  if (!token)
    return (
      <AuthPage heading={HEADING}>
        <p className="mb-3 text-sm leading-relaxed">
          This page only works from the link in our email. Open the whole link again.
        </p>
        <NewLink />
      </AuthPage>
    );
  return (
    <AuthPage heading={HEADING}>
      <form
        noValidate
        className="space-y-5"
        onSubmit={(e) =>
          form.submit(e, [{ field: "password", text: newPasswordProblem(password) }], async () => {
            const { active_keys } = await authApi.reset(token, password);
            forgetMe(); // this device is signed out too
            const state: LoginState = { notice: "saved", activeKeys: active_keys };
            navigate("/login", { replace: true, state });
          })
        }
      >
        <PasswordField
          id="password"
          label="Password"
          autoComplete="new-password"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          error={form.problem("password")}
          hint={`At least ${MIN_PASSWORD} characters. Devices that are signed in to this account are signed out.`}
        />
        <FormError text={form.error} />
        <button type="submit" disabled={form.busy} className={button}>
          {form.busy ? "Saving…" : "Save password"}
        </button>
      </form>
      {form.error && (
        <div className="mt-6">
          <NewLink />
        </div>
      )}
    </AuthPage>
  );
}

export default function ResetPassword() {
  useTitle(HEADING);
  const token = useLinkToken(); // read here, so the address is cleaned even while the site loads
  return (
    <AccountsOnly publicPage>
      <PasswordForm key={token} token={token} />
    </AccountsOnly>
  );
}
