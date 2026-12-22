import { Link, useNavigate } from "react-router-dom";
import { authApi } from "../api";
import AccountsOnly from "../components/AccountsOnly";
import AuthPage from "../components/AuthPage";
import { FormError } from "../components/fields";
import { button, link } from "../lib/ui";
import { useAction } from "../lib/useAction";
import { useLinkToken } from "../lib/useLinkToken";
import { useTitle } from "../lib/useTitle";
import type { LoginNotice } from "./Login";

/** Confirming takes a click: mail scanners open links on their own and would use up the link, or
 * confirm an address nobody asked for. */
function Verify({ token }: { token: string | null }) {
  const navigate = useNavigate();
  const { busy, error, run } = useAction();

  if (!token)
    return (
      <AuthPage heading="Confirm your email">
        <p className="text-sm text-muted">
          This link is not complete. Open the whole link from the email. To get a new one,{" "}
          <Link to="/login" className={link}>
            sign in
          </Link>
          .
        </p>
      </AuthPage>
    );
  return (
    <AuthPage heading="Confirm your email">
      <p className="mb-6 text-sm leading-relaxed text-muted">
        If you just created a Verity account, confirm that this address is yours. If you did not, close this
        page.
      </p>
      <div className="space-y-5">
        <FormError text={error} />
        <button
          type="button"
          disabled={busy}
          className={button}
          onClick={() =>
            run(async () => {
              await authApi.verify(token);
              const notice: LoginNotice = "verified";
              navigate("/login", { replace: true, state: { notice } });
            })
          }
        >
          {busy ? "Confirming…" : "Confirm my email"}
        </button>
      </div>
      {error && (
        <p className="mt-6 text-sm text-muted">
          To get a new link,{" "}
          <Link to="/login" className={link}>
            sign in
          </Link>{" "}
          with your email and password.
        </p>
      )}
    </AuthPage>
  );
}

export default function VerifyEmail() {
  useTitle("Confirm your email");
  const token = useLinkToken();
  return (
    <AccountsOnly publicPage>
      <Verify key={token} token={token} />
    </AccountsOnly>
  );
}
