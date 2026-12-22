import { useEffect, useState, type ReactNode } from "react";
import { api, ApiError, GITHUB_URL } from "../api";
import {
  claimsNote,
  differenceNote,
  kindTitle,
  labelNote,
  LABELS,
  parseBenchmark,
  pct,
  range,
  score,
  SETS,
  type BenchmarkSummary,
  type ModeStats,
  type SetResult,
} from "../lib/benchmark";
import { shortModel } from "../lib/format";
import { useTitle } from "../lib/useTitle";
import { VERDICT } from "../lib/verdict";

const MODES = [
  { key: "single", title: "Single model" },
  { key: "jury", title: "Two-model jury" },
] as const;

const setInfo = (name: string) => SETS.find((s) => s.name === name)!;
const ofTotal = (part: number, total: number) => `${part} of ${total}`;
const usd = (v: number | undefined) => (v === undefined ? "–" : `$${v.toFixed(4)}`);

// ---------------------------------------------------------------- building blocks

function Section({ title, intro, children }: { title: string; intro?: ReactNode; children: ReactNode }) {
  return (
    <section className="mt-14">
      <h2 className="font-serif text-2xl font-light tracking-tight sm:text-3xl">{title}</h2>
      {intro && <div className="mt-3 max-w-2xl space-y-3 leading-relaxed text-muted">{intro}</div>}
      <div className="mt-6">{children}</div>
    </section>
  );
}

/** A table that scrolls sideways inside its own box on a narrow screen. */
function Table({ caption, head, children }: { caption: string; head: ReactNode[]; children: ReactNode }) {
  return (
    <div
      role="region"
      aria-label={caption}
      tabIndex={0}
      className="overflow-x-auto rounded-xl border border-line bg-surface"
    >
      <table className="w-full border-collapse text-left text-sm">
        <caption className="sr-only">{caption}</caption>
        <thead>
          <tr className="text-xs text-muted">
            {head.map((h, i) => (
              <th key={i} scope="col" className="px-4 py-3 align-bottom font-medium">
                {h}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>{children}</tbody>
      </table>
    </div>
  );
}

function Row({ title, note, children }: { title: ReactNode; note?: ReactNode; children: ReactNode }) {
  return (
    <tr className="border-t border-line align-top">
      <th scope="row" className="min-w-36 px-4 py-3 font-medium">
        {title}
        {note && <span className="mt-0.5 block text-xs font-normal leading-relaxed text-muted">{note}</span>}
      </th>
      {children}
    </tr>
  );
}

function Cell({ note, children }: { note?: string; children: ReactNode }) {
  return (
    <td className="whitespace-nowrap px-4 py-3 tabular-nums">
      {children}
      {note && <span className="mt-0.5 block text-xs text-muted">{note}</span>}
    </td>
  );
}

function Fact({ term, children }: { term: string; children: ReactNode }) {
  return (
    <div className="min-w-0">
      <dt className="text-muted">{term}</dt>
      <dd className="break-words font-semibold tabular-nums">{children}</dd>
    </div>
  );
}

// ---------------------------------------------------------------- headline

/** Share right on a fixed 0-100% scale, so small gaps are not blown up, with its interval. */
function ScoreCard({ title, stats, accent }: { title: string; stats: ModeStats; accent: boolean }) {
  const s = score(stats);
  const [low, high] = s.interval;
  return (
    <figure className="rounded-xl border border-line bg-surface p-5">
      <figcaption className="text-sm font-semibold">{title}</figcaption>
      <p className="mt-2 font-serif text-4xl tracking-tight tabular-nums">{pct(s.share)}</p>
      <p className="mt-1 text-sm text-muted tabular-nums">{ofTotal(s.right, s.n)} right</p>
      <div aria-hidden className="relative mt-5 h-2.5 rounded-full bg-line">
        <div
          className={`h-full rounded-full ${accent ? "bg-accent" : "bg-muted"}`}
          style={{ width: `${s.share * 100}%` }}
        />
        <div
          className="absolute -inset-y-1 border-x-2 border-ink before:absolute before:inset-x-0 before:top-1/2 before:h-0.5 before:-translate-y-1/2 before:bg-ink"
          style={{ left: `${low * 100}%`, width: `${(high - low) * 100}%` }}
        />
      </div>
      <div aria-hidden className="mt-2 flex justify-between text-xs text-muted tabular-nums">
        <span>0%</span>
        <span>100%</span>
      </div>
      <p className="mt-2 text-xs leading-relaxed text-muted">
        95% interval: {range(s.interval)}
      </p>
    </figure>
  );
}

function Headline({ b }: { b: BenchmarkSummary }) {
  const set = b.headline;
  const info = setInfo(set.name);
  const harder = SETS.slice(SETS.indexOf(info) + 1);
  const lenient = [set.single, set.jury].some((m) => m && score(m).rule === "lenient");
  const errors = Math.max(set.single?.errors ?? 0, set.jury?.errors ?? 0);
  return (
    <section className="mt-10">
      <h2 className="font-serif text-2xl font-light tracking-tight sm:text-3xl">
        {set.n} claims, {info.title.toLowerCase()} set
      </h2>
      {harder.length > 0 && (
        <p className="mt-4 max-w-2xl rounded-xl border border-dashed border-line bg-surface p-4 text-sm leading-relaxed">
          {harder.length === 1 ? "A harder set of claims has" : "Two harder sets of claims have"} not been
          run yet. {info.name === "core" && "This one is easy, so a score near 100% says little. "}
          Results will appear here after a full run.
        </p>
      )}
      <div className="mt-6 grid gap-4 sm:grid-cols-2">
        {MODES.map(({ key, title }) => {
          const stats = set[key];
          return stats && <ScoreCard key={key} title={title} stats={stats} accent={key === "jury"} />;
        })}
      </div>
      <div className="mt-6 max-w-2xl space-y-3 leading-relaxed text-muted">
        {differenceNote(set) && <p className="text-ink">{differenceNote(set)}</p>}
        <p>
          {claimsNote(set)}Both modes start from the same sources and the same verified quotes. The jury may
          search once more when its two models disagree or find too little.
          {lenient && " Scored with the lenient rule: Misleading also counts for a claim labeled False."}
        </p>
        {errors > 0 && (
          <p>
            {errors} claim{errors === 1 ? "" : "s"} failed with an error and {errors === 1 ? "is" : "are"} left out.
          </p>
        )}
      </div>
      <dl className="mt-6 grid grid-cols-2 gap-x-10 gap-y-4 text-sm sm:flex sm:flex-wrap">
        {set.date && <Fact term="Run on">{set.date}</Fact>}
        <Fact term="Labels checked by two people">
          {ofTotal(set.labels?.checked_by_two ?? 0, set.labels?.total ?? set.claimsTotal ?? set.n)}
        </Fact>
        {set.jury?.agreement_rate !== undefined && <Fact term="Models agreed">{pct(set.jury.agreement_rate)}</Fact>}
        {set.jury?.debate_rate !== undefined && <Fact term="Searched again">{pct(set.jury.debate_rate)}</Fact>}
      </dl>
    </section>
  );
}

// ---------------------------------------------------------------- sets side by side

function SetScore({ stats }: { stats: ModeStats | null }) {
  if (!stats) return <>–</>;
  const s = score(stats);
  return (
    <>
      <span className="font-semibold">{pct(s.share)}</span>
      {s.rule === "lenient" && <span className="text-muted"> lenient</span>}
      <span className="mt-0.5 block text-xs text-muted">{range(s.interval)}</span>
      {s.rule === "exact" && stats.correct !== undefined && (
        <span className="block text-xs text-muted">{pct(stats.correct / stats.n)} lenient</span>
      )}
    </>
  );
}

function Sets({ sets }: { sets: SetResult[] }) {
  return (
    <Section
      title="From easy to hard"
      intro={
        <p>
          A verdict must match the label to count. The lenient score also accepts Misleading for a claim
          labeled False, as the first run did. Each row is the last run of that set, so Verity may have
          changed between them.
        </p>
      }
    >
      <Table caption="Results of each claim set" head={["Set", "Claims", "Single model", "Two-model jury", "Run on"]}>
        {SETS.map(({ name, title, about }) => {
          const set = sets.find((s) => s.name === name);
          return (
            <Row key={name} title={title} note={about}>
              {set ? (
                <>
                  <Cell>{set.n}</Cell>
                  <Cell><SetScore stats={set.single} /></Cell>
                  <Cell><SetScore stats={set.jury} /></Cell>
                  <Cell>{set.date ?? "–"}</Cell>
                </>
              ) : (
                <td colSpan={4} className="px-4 py-3 text-muted">Not run yet</td>
              )}
            </Row>
          );
        })}
      </Table>
    </Section>
  );
}

// ---------------------------------------------------------------- detail of the headline set

type Modes = { title: string; stats: ModeStats }[];

function Misses({ title, stats }: { title: string; stats: ModeStats }) {
  const { misses } = stats.stages!;
  const total = misses.search + misses.reading + misses.judging;
  return (
    <figure className="rounded-xl border border-line bg-surface p-5">
      <figcaption className="flex justify-between gap-2 text-sm">
        <span className="font-semibold">{title}</span>
        <span className="text-muted tabular-nums">{total} wrong</span>
      </figcaption>
      <dl className="mt-4 space-y-3 text-sm">
        {([["Search", misses.search], ["Reading", misses.reading], ["Judging", misses.judging]] as const).map(
          ([stage, count]) => (
            <div key={stage} className="flex items-center gap-3">
              <dt className="w-18 text-muted">{stage}</dt>
              <dd className="flex flex-1 items-center gap-3 font-medium tabular-nums">
                <span aria-hidden className="h-2.5 flex-1 rounded-full bg-line">
                  <span
                    className="block h-full rounded-full bg-note"
                    style={{ width: `${total ? (count / total) * 100 : 0}%` }}
                  />
                </span>
                <span className="w-8 text-right">{count}</span>
              </dd>
            </div>
          ),
        )}
      </dl>
    </figure>
  );
}

function StageSection({ modes }: { modes: Modes }) {
  const withStages = modes.filter((m) => m.stats.stages);
  if (!withStages.length) return null;
  const cells = (text: (m: ModeStats) => string, note?: (m: ModeStats) => string | undefined) =>
    withStages.map(({ title, stats }) => <Cell key={title} note={note?.(stats)}>{text(stats)}</Cell>);
  return (
    <Section
      title="Where it goes wrong"
      intro={
        <p>
          Every wrong verdict is put down to one stage. <strong className="font-medium text-ink">Search</strong>:
          no source pointed to the right answer. <strong className="font-medium text-ink">Reading</strong>: the
          evidence page was there, but no usable quote came out of it.{" "}
          <strong className="font-medium text-ink">Judging</strong>: the evidence was there, and the verdict was
          still wrong.
        </p>
      }
    >
      <div className="grid gap-4 sm:grid-cols-2">
        {withStages.map((m) => <Misses key={m.title} {...m} />)}
      </div>
      <div className="mt-4">
        <Table caption="What each stage did" head={["Stage", ...withStages.map((m) => m.title)]}>
          <Row title="Search found the evidence page" note="Claims with no settled answer have no such page.">
            {cells(
              (m) => ofTotal(m.stages!.search.page, m.stages!.search.n),
              (m) => `+${m.stages!.search.site} same site`,
            )}
          </Row>
          <Row title="Reading found a quote that points to the right label">
            {cells((m) => ofTotal(m.stages!.reading.right_quote, m.stages!.reading.n))}
          </Row>
          <Row title="Quotes dropped" note="Code could not find them on the page.">
            {cells(({ stages }) => ofTotal(stages!.reading.dropped_quotes, stages!.reading.quotes + stages!.reading.dropped_quotes))}
          </Row>
          <Row title="Judging was right when the evidence was there">
            {cells((m) => ofTotal(m.stages!.judging.exact, m.stages!.judging.n))}
          </Row>
          {withStages.some((m) => m.stats.gold) && (
            <Row title="Right when handed the evidence page" note="No search needed. Below it: the same claims with its own search.">
              {cells(
                ({ gold }) => (gold ? ofTotal(gold.exact, gold.n) : "–"),
                ({ gold }) => gold && `${gold.with_search} with search`,
              )}
            </Row>
          )}
        </Table>
      </div>
    </Section>
  );
}

function KindSection({ modes }: { modes: Modes }) {
  const kinds = modes.find((m) => m.stats.byKind)?.stats.byKind;
  if (!kinds || Object.keys(kinds).length < 2) return null;
  return (
    <Section title="By kind of claim" intro={<p>Each kind has few claims, so these are counts and not percentages.</p>}>
      <Table caption="Right verdicts by kind of claim" head={["Kind", ...modes.map((m) => m.title)]}>
        {Object.keys(kinds).map((kind) => (
          <Row key={kind} title={kindTitle(kind)}>
            {modes.map(({ title, stats }) => {
              const k = stats.byKind?.[kind];
              return <Cell key={title}>{k ? ofTotal(k.exact, k.n) : "–"}</Cell>;
            })}
          </Row>
        ))}
      </Table>
    </Section>
  );
}

function Confusion({ title, stats }: { title: string; stats: ModeStats }) {
  const rows = LABELS.filter((l) => stats.confusion?.[l]);
  return (
    <div className="min-w-0">
      <h3 className="mb-3 text-sm font-semibold">{title}</h3>
      <Table
        caption={`${title}: labels against verdicts`}
        head={["Label", ...LABELS.map((l) => <span key={l} className="-mx-3 block text-center">{VERDICT[l].title}</span>)]}
      >
        {rows.map((label) => {
          const row = stats.confusion![label]!;
          const total = LABELS.reduce((sum, l) => sum + row[l], 0);
          return (
            <tr key={label} className="border-t border-line">
              <th scope="row" className={`px-4 py-3 font-medium ${VERDICT[label].text}`}>{VERDICT[label].title}</th>
              {LABELS.map((verdict) => (
                <td key={verdict} className="p-1 text-center tabular-nums">
                  <span
                    className={`block rounded py-2 ${verdict === label ? "font-semibold ring-1 ring-inset ring-accent" : ""} ${row[verdict] ? "" : "text-muted"}`}
                    // One hue: the larger the share of this label, the stronger.
                    style={{ background: `color-mix(in srgb, var(--color-accent) ${total ? Math.round((row[verdict] / total) * 40) : 0}%, transparent)` }}
                  >
                    {row[verdict]}
                  </span>
                </td>
              ))}
            </tr>
          );
        })}
      </Table>
    </div>
  );
}

function ConfusionSection({ modes }: { modes: Modes }) {
  const shown = modes.filter((m) => m.stats.confusion);
  if (!shown.length) return null;
  return (
    <Section
      title="Label against verdict"
      intro={<p>Rows are the labels, columns the verdicts Verity gave. The outlined cells are the right ones.</p>}
    >
      <div className="grid gap-6 lg:grid-cols-2">
        {shown.map((m) => <Confusion key={m.title} {...m} />)}
      </div>
    </Section>
  );
}

function CostSection({ modes }: { modes: Modes }) {
  if (!modes.some((m) => m.stats.avg_cost_usd !== undefined)) return null;
  const split = modes.some((m) => m.stats.avg_search_cost_usd !== undefined);
  const cells = (text: (m: ModeStats) => string) =>
    modes.map(({ title, stats }) => <Cell key={title}>{text(stats)}</Cell>);
  return (
    <Section title="Cost and time per claim">
      <Table caption="Average cost and time per claim" head={["", ...modes.map((m) => m.title)]}>
        <Row title="Models" note="Nebius Token Factory">
          {cells((m) => usd(split ? m.avg_model_cost_usd : m.avg_cost_usd))}
        </Row>
        {split ? (
          <>
            <Row title="Search" note="Tavily credits">{cells((m) => usd(m.avg_search_cost_usd))}</Row>
            <Row title="Together">{cells((m) => usd(m.avg_cost_usd))}</Row>
          </>
        ) : (
          <Row title="Search">
            <td colSpan={modes.length} className="px-4 py-3 text-muted">Not measured in this run</td>
          </Row>
        )}
        <Row title="Time">{cells((m) => (m.avg_time_s === undefined ? "–" : `${m.avg_time_s.toFixed(1)} s`))}</Row>
      </Table>
    </Section>
  );
}

function Method({ b }: { b: BenchmarkSummary }) {
  const { models, labels } = b.headline;
  const link = "font-medium text-ink underline decoration-accent underline-offset-4";
  const file = (path: string, text: string) => (
    <a href={`${GITHUB_URL}/blob/main/${path}`} target="_blank" rel="noopener noreferrer" className={link}>
      {text}
    </a>
  );
  const term = "font-medium text-ink";
  return (
    <Section title="How to read this">
      <div className="max-w-2xl space-y-3 text-sm leading-relaxed text-muted">
        <p><span className={term}>Labels.</span> {labelNote(labels)}</p>
        {b.rule && <p><span className={term}>Scoring.</span> {b.rule}</p>}
        <p>
          <span className={term}>Interval.</span> With this many claims, the true share is likely to lie
          somewhere in the 95% interval. Web search results also change from day to day.
        </p>
        {(models?.fast || models?.judge) && (
          <p>
            <span className={term}>Models.</span>{" "}
            {models.fast && <>fast <code className="break-all font-mono text-xs">{shortModel(models.fast)}</code></>}
            {models.fast && models.judge && ", "}
            {models.judge && <>judge <code className="break-all font-mono text-xs">{shortModel(models.judge)}</code></>}
          </p>
        )}
        <p>
          The {file("eval", "claims and their labels")} are public, and so are the{" "}
          {file("eval/results/latest.md", "full tables of every set")}. Numbers are written by{" "}
          <code className="font-mono text-xs">scripts/run_eval.py</code> and never edited by hand.
        </p>
      </div>
    </Section>
  );
}

function Results({ b }: { b: BenchmarkSummary }) {
  const modes = MODES.flatMap(({ key, title }) => {
    const stats = b.headline[key];
    return stats ? [{ title, stats }] : [];
  });
  return (
    <>
      <Headline b={b} />
      <Sets sets={b.sets} />
      <StageSection modes={modes} />
      <KindSection modes={modes} />
      <ConfusionSection modes={modes} />
      <CostSection modes={modes} />
      <Method b={b} />
    </>
  );
}

function ComingSoon() {
  return (
    <div className="mt-10 rounded-2xl border border-dashed border-line bg-surface p-8 sm:p-10">
      <p className="font-serif text-2xl tracking-tight">No results yet</p>
      <p className="mt-3 max-w-xl leading-relaxed text-muted">
        Real numbers will appear here once a full run is done. We don't publish estimates.
      </p>
    </div>
  );
}

type Load = { state: "loading" } | { state: "empty" } | { state: "error" } | { state: "ready"; b: BenchmarkSummary };

export default function Benchmark() {
  useTitle("Benchmark");
  const [load, setLoad] = useState<Load>({ state: "loading" });

  useEffect(() => {
    let alive = true;
    api
      .benchmark()
      .then((d) => {
        if (!alive) return;
        const b = parseBenchmark(d);
        setLoad(b ? { state: "ready", b } : { state: "empty" });
      })
      .catch((e) => {
        if (!alive) return;
        // 404 = no results file yet; anything else is a real failure to load.
        setLoad(e instanceof ApiError && e.status === 404 ? { state: "empty" } : { state: "error" });
      });
    return () => {
      alive = false;
    };
  }, []);

  return (
    <article className="pt-6 sm:pt-12">
      <p className="eyebrow text-accent">Benchmark</p>
      <h1 className="mt-3 max-w-3xl font-serif text-4xl leading-[1.1] tracking-tight sm:text-5xl">
        Measured, not claimed.
      </h1>
      <p className="mt-5 max-w-2xl text-lg leading-relaxed text-muted">
        One fast model alone versus the two-model jury, on the same claims and the same sources.
      </p>

      {load.state === "loading" ? (
        <div role="status" className="mt-10 grid gap-4 sm:grid-cols-2" aria-busy="true" aria-label="Loading benchmark">
          {[0, 1].map((i) => (
            <div key={i} className="h-36 animate-pulse rounded-xl bg-line motion-reduce:animate-none" />
          ))}
        </div>
      ) : load.state === "error" ? (
        <div role="alert" className="mt-10 rounded-2xl border border-line bg-surface p-8">
          <p className="font-semibold">Couldn't load the benchmark.</p>
          <p className="mt-2 text-sm text-muted">Check your connection and reload the page.</p>
        </div>
      ) : load.state === "empty" ? (
        <ComingSoon />
      ) : (
        <Results b={load.b} />
      )}
    </article>
  );
}
