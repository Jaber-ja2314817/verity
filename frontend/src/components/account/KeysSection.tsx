import { useState } from "react";
import { Link } from "react-router-dom";
import { accountApi } from "../../api";
import { formatDay } from "../../lib/format";
import { button, link } from "../../lib/ui";
import { useAction, useForm } from "../../lib/useAction";
import { useLoad } from "../../lib/useLoad";
import type { CreatedAccountKey, Me } from "../../types";
import ConfirmButton from "../ConfirmButton";
import { FormError, TextField } from "../fields";
import LoadError from "../LoadError";
import NewKey from "../NewKey";
import Section from "./Section";

const MAX_NAME = 80;

export default function KeysSection({ me }: { me: Me }) {
  const { data: keys, error, reload } = useLoad(accountApi.keys);
  const [created, setCreated] = useState<CreatedAccountKey | null>(null);
  const [name, setName] = useState("");
  const form = useForm();
  const revoke = useAction();
  const allowed = me.plan.api_keys;
  const full = keys !== null && keys.length >= allowed;

  return (
    <Section title="API keys">
      <p className="text-sm leading-relaxed text-muted">
        Use Verity from your own software. All keys share the claims of your account.{" "}
        <Link to="/developers" className={link}>
          How to use the API
        </Link>
      </p>
      <div className="mt-5 space-y-5">
        {created && <NewKey key={created.id} name={created.name} value={created.key} onDone={() => setCreated(null)} />}
        {error && <LoadError text={error} onRetry={reload} />}
        {!keys && !error && <p className="text-sm text-muted">Loading…</p>}
        {keys && keys.length > 0 && (
          <ul className="border-t border-line">
            {keys.map((k) => (
              <li key={k.id} className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 border-b border-line py-3">
                <div className="min-w-0">
                  <p className="text-sm break-words">{k.name}</p>
                  <p className="mt-0.5 text-xs text-muted">
                    <span className="font-mono">{k.prefix}…</span> created {formatDay(k.created_at)}
                  </p>
                </div>
                <ConfirmButton
                  label="Revoke"
                  confirm="Click again to revoke"
                  disabled={revoke.busy}
                  onConfirm={() =>
                    revoke.run(async () => {
                      await accountApi.revokeKey(k.id);
                      if (created?.id === k.id) setCreated(null);
                      reload();
                    })
                  }
                />
              </li>
            ))}
          </ul>
        )}
        <FormError text={revoke.error} />
        {full ? (
          <p className="text-sm text-muted">
            {allowed === 0
              ? "Your plan has no API keys."
              : `Your plan allows ${allowed} active key${allowed === 1 ? "" : "s"}. Revoke one to create another.`}
          </p>
        ) : (
          keys && (
            <form
              noValidate
              className="max-w-md space-y-4"
              onSubmit={(e) =>
                form.submit(
                  e,
                  [{ field: "key-name", text: name.trim() ? null : "Give the key a name." }],
                  async () => {
                    setCreated(await accountApi.createKey(name.trim()));
                    setName("");
                    reload();
                  },
                )
              }
            >
              <TextField
                id="key-name"
                label="Name of the new key"
                placeholder="Where you will use it"
                autoComplete="off"
                maxLength={MAX_NAME}
                value={name}
                onChange={(e) => setName(e.target.value)}
                error={form.problem("key-name")}
              />
              <FormError text={form.error} />
              <button type="submit" disabled={form.busy} className={button}>
                {form.busy ? "Creating…" : "Create key"}
              </button>
            </form>
          )
        )}
      </div>
    </Section>
  );
}
