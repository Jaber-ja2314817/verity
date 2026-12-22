import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import CodeBlock from "../components/CodeBlock";
import { checkExample, usageExample } from "../lib/developers";
import { useSite } from "../lib/site";
import { link } from "../lib/ui";
import { useTitle } from "../lib/useTitle";

const RESULT = `{
  "id": "k3T9xQ1aB2c",
  "status": "done",
  "claims_counted": 1,
  "claims": [
    {
      "id": 1,
      "text": "The Eiffel Tower was completed in 1889.",
      "failed": false,
      "verdict": "TRUE",
      "confidence": 96,
      "explanation": "...",
      "models_agreed": true,
      "search": "web",
      "checked_at": "2026-12-20T14:12:00+00:00",
      "sources": [
        {
          "url": "https://...",
          "domain": "...",
          "published_date": "2025-05-01",
          "reliability": "high",
          "stance": "supports",
          "quote": "Sentence copied word for word from the page.",
          "cited": true
        }
      ]
    }
  ]
}`;

const USAGE = `{
  "key_id": "...",
  "name": "...",
  "rate_per_minute": 10,
  "daily_quota": 100,
  "used_today": 4,
  "remaining_today": 96,
  "month": "2026-12",
  "monthly_claims": 1000,
  "claims_used": 212,
  "claims_remaining": 788
}`;

const ERRORS: [string, string][] = [
  ["400", "Invalid body: text too short or too long, text and url together, or an unknown mode."],
  ["401", "Missing, wrong or revoked API key."],
  ["404", "Unknown check id, or a check that belongs to another key."],
  [
    "429",
    "A limit of your key is reached: checks per minute, checks per day or claims per month. detail says which one, Retry-After how many seconds to wait. It is 30 when only checks that are still running hold your last claims of the month: some may be free again when they end.",
  ],
  [
    "503",
    "The Verity API as a whole has reached its daily capacity. Your key is fine. It resets at 00:00 UTC; Retry-After says how many seconds that is.",
  ],
];

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="mt-10">
      <h2 className="font-serif text-2xl font-light tracking-tight">{title}</h2>
      <div className="mt-4 space-y-4 text-[15px] leading-relaxed">{children}</div>
    </section>
  );
}

/** Where keys come from. Nothing while it is not known whether this site has accounts. */
function GetKey() {
  const { status, accounts, me } = useSite();
  if (status === "loading") return null;
  if (!accounts) return "Keys are issued by the Verity team.";
  return (
    <>
      Create a key on{" "}
      <Link to={me ? "/account" : "/login"} className={link}>
        your account page
      </Link>
      {!me && (
        <>
          {" "}
          (
          <Link to="/signup" className={link}>
            create an account
          </Link>{" "}
          first if you have none)
        </>
      )}
      .
    </>
  );
}

const Code = ({ children }: { children: string }) => <code className="font-mono text-sm">{children}</code>;

export default function Developers() {
  useTitle("Verity API");
  const { accounts } = useSite();
  const origin = window.location.origin;
  return (
    <article className="max-w-[44rem]">
      <p className="eyebrow text-accent">For developers</p>
      <h1 className="mt-4 font-serif text-[2.35rem] font-light leading-[1.12] tracking-[-0.02em]">
        Put Verity inside your app.
      </h1>
      <p className="mt-5 text-base leading-relaxed text-muted">
        Send a claim, a headline or an article link. Get back a verdict, a confidence score and the
        sources, with every quote verified against the page. <GetKey />
      </p>

      <Section title="Quick start">
        <p>
          Replace <Code>vrt_YOUR_KEY</Code> with your key.{" "}
          <Code>wait=true</Code> holds the request until the verdict is
          ready, usually 10 to 30 seconds.
        </p>
        <CodeBlock label="check example" code={checkExample(origin, "The Eiffel Tower was completed in 1889.")} />
        <p className="text-muted">Without wait=true you get an id straight away and poll for the result:</p>
        <CodeBlock label="poll example" code={`curl ${origin}/v1/checks/CHECK_ID \\\n  -H "Authorization: Bearer vrt_YOUR_KEY"`} />
      </Section>

      <Section title="Send">
        <ul className="list-disc space-y-2 pl-5">
          <li>
            <Code>text</Code> or <Code>url</Code>, not
            both. Text can be a claim, a headline or a pasted article (up to 5,000 characters).
          </li>
          <li>
            <Code>mode</Code>: <strong>auto</strong> (news search for recent
            events, web for settled facts), <strong>news</strong> (news first) or <strong>web</strong>.
          </li>
          <li>
            <Code>fresh</Code>: true searches again even if the same claim was checked recently. Without it, a
            recent result can be reused, which is faster.
          </li>
        </ul>
      </Section>

      <Section title="Get back">
        <CodeBlock label="example result" code={RESULT} />
        <ul className="list-disc space-y-2 pl-5">
          <li>
            <Code>verdict</Code> is TRUE, FALSE, MISLEADING or UNVERIFIED.{" "}
            <strong>UNVERIFIED means there wasn't enough reliable evidence. It does not mean false.</strong>
          </li>
          <li>
            <Code>failed</Code> is true when a claim could not be checked, for example because the search was
            down. Its <Code>verdict</Code> is then only a placeholder: do not show or use it. The claim is not
            counted, so you can send it again. The other claims of the check are not affected.
          </li>
          <li>
            <Code>confidence</Code> is 0 to 100. Each{" "}
            <Code>quote</Code> is verified to appear in its source.
          </li>
          <li>
            <Code>models_agreed</Code> is false when the two independent models
            disagreed and a debate round decided.
          </li>
          <li>
            <Code>checked_at</Code> is when the claim was checked. It is earlier than <Code>created_at</Code> of the
            check when a recent result was reused. The search results can be a few hours older still. Send{" "}
            <Code>fresh</Code> as true to search again.
          </li>
          <li>
            <Code>claims_counted</Code> is how many claims the check used from your monthly claims: one for each
            claim that was answered, reused results included. A claim that <Code>failed</Code> does not count. It is
            null until the check is finished, and 0 when the whole check failed.
          </li>
          <li>
            <Code>skipped_claims</Code> lists statements that were not checked, each with a <Code>reason</Code>:
            not checkable, or over the number of claims the check could use.
          </li>
        </ul>
      </Section>

      <Section title="Limits and errors">
        <p>
          Every key has three limits: checks per minute, checks per day and claims per month. A claim is one
          factual statement; a check covers up to 3. See yours with:
        </p>
        <CodeBlock label="usage example" code={usageExample(origin)} />
        <CodeBlock label="example usage answer" code={USAGE} />
        <ul className="list-disc space-y-2 pl-5">
          <li>
            Days and months are in UTC. <Code>monthly_claims</Code> and <Code>claims_remaining</Code> are null for
            a key without a monthly limit.
          </li>
          <li>
            A running check already counts the claims it may need in <Code>claims_used</Code>. What it does not
            use is given back when it ends.
          </li>
          <li>When fewer claims are left than a check needs, it checks as many as it can and skips the rest.</li>
          {accounts && <li>Keys of one account share the limits of its plan.</li>}
        </ul>
        <table className="w-full border-collapse text-sm">
          <tbody>
            {ERRORS.map(([code, text]) => (
              <tr key={code} className="border-t border-line align-top">
                <td className="w-14 py-2 pr-3 font-mono text-muted">{code}</td>
                <td className="py-2">{text}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Section>

      <Section title="Try it in the browser">
        <p>
          The interactive docs let you send real requests: open{" "}
          <a href="/v1/docs" className="border-b border-muted hover:border-accent hover:text-accent">
            /v1/docs
          </a>
          , click <strong>Authorize</strong>, paste your key, then use <strong>Try it out</strong>.
        </p>
        <p className="text-muted">
          Back to the <Link to="/" className="border-b border-muted hover:border-accent hover:text-accent">fact-checker</Link>.
        </p>
      </Section>
    </article>
  );
}
