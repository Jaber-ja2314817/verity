/** The answers say what the server does (backend/app/usage.py and billing.py): change them together. */
function questions(billing: boolean): { q: string; a: string[] }[] {
  return [
    {
      q: "What counts as a claim?",
      a: [
        "One factual statement that can be checked, such as “The Eiffel Tower was completed in 1889.” Opinions, predictions and open questions are set aside and do not count.",
        "A claim counts when it gets an answer, also when the answer is Unverified or comes from a recent result. A claim that couldn't be checked does not count.",
      ],
    },
    {
      q: "What happens when my claims run out?",
      a: [
        "New checks are refused until your claims reset. Nothing extra is charged, and you can still open your earlier checks. When a check needs more claims than you have left, it checks as many as it can and skips the rest.",
        ...(billing
          ? ["You can also move to a larger plan. The claims you already used this month count there too."]
          : []),
      ],
    },
    {
      q: "When do claims reset?",
      a: [
        `On the 1st of each month at 00:00 UTC, whatever day you signed up${billing ? " or paid" : ""}. Unused claims do not carry over. The limit on checks a day starts again every day at 00:00 UTC.`,
      ],
    },
    {
      q: "Do the website and API keys share claims?",
      a: [
        "Yes. Claims and limits belong to your account. A check on the website and a check with any of your API keys use the same ones.",
      ],
    },
    {
      q: "How do I cancel?",
      a: [
        billing
          ? "On your account page, under Manage billing. You keep the plan until the paid period ends, then your account returns to the free plan. To move to a smaller plan, cancel first and choose the smaller one after that."
          : "The free plan costs nothing, so there is nothing to cancel. Once paid plans are on sale, you cancel on your account page and keep the plan until the paid period ends.",
      ],
    },
    {
      q: "Who handles payment and tax?",
      a: [
        `${billing ? "Paddle does." : "Paid plans are not on sale yet. Once they are, Paddle does."} It takes the payment, adds tax where it applies and sends the invoice, so Verity never sees your card. The prices on this page are in US dollars, before tax.`,
      ],
    },
  ];
}

export default function Questions({ billing }: { billing: boolean }) {
  return (
    <div className="-my-4">
      {questions(billing).map(({ q, a }) => (
        <details key={q} className="group border-line not-first:border-t">
          <summary className="flex cursor-pointer list-none items-baseline justify-between gap-4 py-4 text-[15px] transition-colors hover:text-accent [&::-webkit-details-marker]:hidden">
            {q}
            <span aria-hidden className="text-muted">
              <span className="group-open:hidden">+</span>
              <span className="hidden group-open:inline">−</span>
            </span>
          </summary>
          <div className="max-w-[60ch] space-y-3 pb-5 text-sm leading-relaxed text-muted">
            {a.map((text) => (
              <p key={text}>{text}</p>
            ))}
          </div>
        </details>
      ))}
    </div>
  );
}
