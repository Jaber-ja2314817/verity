import { useState } from "react";
import { accountApi } from "../../api";
import { keysNote, MIN_PASSWORD, newPasswordProblem } from "../../lib/credentials";
import { deletionNote } from "../../lib/plans";
import { button, ghost } from "../../lib/ui";
import { useForm } from "../../lib/useAction";
import type { Me } from "../../types";
import { FormError, PasswordField } from "../fields";
import Section from "./Section";

/** Tells password managers which account a password form is about. */
function HiddenUsername({ email }: { email: string }) {
  return <input type="text" autoComplete="username" value={email} readOnly hidden />;
}

/** Read out when it appears; `activeKeys` null: nothing was changed yet. */
function PasswordChanged({ activeKeys }: { activeKeys: number | null }) {
  const keys = activeKeys === null ? null : keysNote(activeKeys, "above, under API keys");
  return (
    <div role="status" className="space-y-1 text-sm leading-relaxed text-accent">
      {activeKeys !== null && <p>Password changed. Your other devices were signed out.</p>}
      {keys && <p>{keys}</p>}
    </div>
  );
}

export function PasswordSection({ me }: { me: Me }) {
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [activeKeys, setActiveKeys] = useState<number | null>(null); // known once the password is changed
  const form = useForm();
  return (
    <Section title="Password">
      <form
        noValidate
        className="max-w-md space-y-4"
        onSubmit={(e) => {
          setActiveKeys(null);
          form.submit(
            e,
            [
              { field: "current-password", text: current ? null : "Enter your current password." },
              { field: "new-password", text: newPasswordProblem(next) },
            ],
            async () => {
              const { active_keys } = await accountApi.changePassword(current, next);
              setCurrent("");
              setNext("");
              setActiveKeys(active_keys);
            },
          );
        }}
      >
        <HiddenUsername email={me.user.email} />
        <PasswordField
          id="current-password"
          label="Current password"
          autoComplete="current-password"
          value={current}
          onChange={(e) => setCurrent(e.target.value)}
          error={form.problem("current-password")}
        />
        <PasswordField
          id="new-password"
          label="New password"
          autoComplete="new-password"
          value={next}
          onChange={(e) => setNext(e.target.value)}
          error={form.problem("new-password")}
          hint={`At least ${MIN_PASSWORD} characters. Your other devices are signed out.`}
        />
        <FormError text={form.error} />
        <PasswordChanged activeKeys={activeKeys} />
        <button type="submit" disabled={form.busy} className={button}>
          {form.busy ? "Changing…" : "Change password"}
        </button>
      </form>
    </Section>
  );
}

export function DeleteSection({ me, onDeleted }: { me: Me; onDeleted: () => void }) {
  const [open, setOpen] = useState(false);
  const [password, setPassword] = useState("");
  const form = useForm();
  const plan = deletionNote(me.subscription);
  return (
    <Section title="Delete account">
      <p className="text-sm leading-relaxed text-muted">
        This deletes your account, your API keys and all your checks. Links to your checks stop working. It can't
        be undone.
      </p>
      {plan && <p className="mt-2 text-sm leading-relaxed text-v-misleading">{plan}</p>}
      {!open ? (
        <button type="button" className={`${ghost} mt-4`} onClick={() => setOpen(true)}>
          Delete account…
        </button>
      ) : (
        <form
          noValidate
          className="mt-5 max-w-md space-y-4"
          onSubmit={(e) =>
            form.submit(
              e,
              [{ field: "delete-password", text: password ? null : "Enter your password to confirm." }],
              async () => {
                await accountApi.deleteAccount(password);
                onDeleted();
              },
            )
          }
        >
          <HiddenUsername email={me.user.email} />
          <PasswordField
            id="delete-password"
            label="Your password, to confirm"
            autoComplete="current-password"
            autoFocus
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            error={form.problem("delete-password")}
          />
          <FormError text={form.error} />
          <div className="flex flex-wrap items-center gap-3">
            <button
              type="submit"
              disabled={form.busy}
              className="border border-v-false px-5 py-2.5 text-sm text-v-false transition hover:bg-v-false-bg disabled:cursor-not-allowed disabled:opacity-60"
            >
              {form.busy ? "Deleting…" : "Delete my account"}
            </button>
            <button
              type="button"
              disabled={form.busy}
              className={ghost}
              onClick={() => {
                setOpen(false);
                setPassword("");
              }}
            >
              Keep it
            </button>
          </div>
        </form>
      )}
    </Section>
  );
}
