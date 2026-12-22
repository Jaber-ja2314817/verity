import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import { api } from "../api";
import AccountsOnly from "../components/AccountsOnly";
import Section from "../components/account/Section";
import { MAX_TEXT } from "../components/InputBox";
import LoadError from "../components/LoadError";
import ClaimSlider from "../components/pricing/ClaimSlider";
import PlanCards from "../components/pricing/PlanCards";
import Questions from "../components/pricing/Questions";
import { MAX_CLAIMS } from "../lib/claims";
import { cheapestFit, num, startClaims, yetOrNow } from "../lib/plans";
import { useFreshMe, useSite } from "../lib/site";
import { useLoad } from "../lib/useLoad";
import { useTitle } from "../lib/useTitle";
import type { Me, PlanList } from "../types";

const INCLUDED: { title: string; text: string }[] = [
  {
    title: "Quotes checked by code",
    text: "Every quote is looked up on the page it came from. If it is not there, you never see it.",
  },
  {
    title: "Two models for each claim",
    text: "Two NVIDIA Nemotron models judge the same evidence separately. If they disagree, the stronger one makes the final ruling, after another search if evidence is missing.",
  },
  {
    title: "The full record",
    text: "Each result lists its sources, every model call and what the models and the search cost us.",
  },
  {
    title: "Text or a link",
    text: `Paste a text of up to ${num(MAX_TEXT)} characters, or the address of an article.`,
  },
  {
    title: "A list of your checks",
    text: "Your account page shows your latest checks, so you can open them again.",
  },
  {
    title: "The API",
    text: "Create a key on your account page and check claims from your own software.",
  },
];

function Included() {
  return (
    <dl className="grid gap-x-10 gap-y-6 sm:grid-cols-2">
      {INCLUDED.map((x) => (
        <div key={x.title}>
          <dt className="text-sm font-semibold">{x.title}</dt>
          <dd className="mt-1 text-sm leading-relaxed text-muted">{x.text}</dd>
        </div>
      ))}
    </dl>
  );
}

function Plans({ list: { plans, billing }, me }: { list: PlanList; me: Me | null }) {
  const [params] = useSearchParams(); // ?plan=pro: chosen before signing up
  const [picked, setPicked] = useState<number | null>(null);
  const claims = picked ?? startClaims(plans, me, params.get("plan"));
  return (
    <>
      {!billing && (
        <p className="mt-6 border-l-2 border-accent pl-3 text-sm leading-relaxed">
          Paid plans are not on sale {yetOrNow(me)}. The free account works today.
        </p>
      )}
      <div className="mt-10">
        <ClaimSlider plans={plans} claims={claims} onChange={setPicked} />
        <PlanCards plans={plans} me={me} billing={billing} fit={cheapestFit(plans, claims)} />
      </div>
      <div className="mt-16">
        <Section title="Every plan includes">
          <Included />
        </Section>
        <Section title="Common questions">
          <Questions me={me} billing={billing} />
        </Section>
      </div>
    </>
  );
}

function PricingPage() {
  const { me } = useSite();
  const { data, error, reload } = useLoad(api.plans);
  return (
    <article>
      <p className="eyebrow text-accent">Pricing</p>
      <h1 className="mt-4 font-serif text-[2.35rem] font-light leading-[1.12] tracking-[-0.02em] text-balance">
        Plans, measured in claims.
      </h1>
      <p className="mt-4 text-base leading-relaxed text-muted">
        A claim is one factual statement. A check covers up to {MAX_CLAIMS} of them.
      </p>
      {error && (
        <div className="mt-6">
          <LoadError text={error} onRetry={reload} />
        </div>
      )}
      {!data && !error && <p className="mt-6 text-sm text-muted">Loading…</p>}
      {data && <Plans list={data} me={me} />}
    </article>
  );
}

export default function Pricing() {
  useTitle("Pricing");
  useFreshMe();
  return (
    <AccountsOnly publicPage>
      <PricingPage />
    </AccountsOnly>
  );
}
