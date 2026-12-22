import { useEffect, useRef, type ReactNode } from "react";
import { title } from "../lib/ui";

/** Frame of the sign-in pages. `answer`: this replaces a form that was just sent, so the focus moves
 * to the heading. The button that had it is gone, and screen readers then read what happened. */
export default function AuthPage({
  heading,
  answer = false,
  children,
}: {
  heading: string;
  answer?: boolean;
  children: ReactNode;
}) {
  const h1 = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    if (answer) h1.current?.focus();
  }, [answer]);
  return (
    <section className="max-w-md">
      <p className="eyebrow text-accent">Account</p>
      <h1 ref={h1} tabIndex={answer ? -1 : undefined} className={`${title} focus:outline-none`}>
        {heading}
      </h1>
      <div className="mt-6">{children}</div>
    </section>
  );
}
