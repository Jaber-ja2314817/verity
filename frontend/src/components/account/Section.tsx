import { useId, type ReactNode } from "react";
import { subtitle } from "../../lib/ui";

/** One part of the account page: its name on the left, the content on the right. */
export default function Section({ title, children }: { title: string; children: ReactNode }) {
  const id = useId();
  return (
    <section
      aria-labelledby={id}
      className="grid gap-4 border-t border-line py-8 sm:grid-cols-[11rem_minmax(0,1fr)] sm:gap-8"
    >
      <h2 id={id} className={subtitle}>
        {title}
      </h2>
      <div className="min-w-0">{children}</div>
    </section>
  );
}
