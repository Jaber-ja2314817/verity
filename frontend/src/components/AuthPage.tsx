import type { ReactNode } from "react";
import { title } from "../lib/ui";

/** Frame of the sign-in pages. */
export default function AuthPage({ heading, children }: { heading: string; children: ReactNode }) {
  return (
    <section className="max-w-md">
      <p className="eyebrow text-accent">Account</p>
      <h1 className={title}>{heading}</h1>
      <div className="mt-6">{children}</div>
    </section>
  );
}
