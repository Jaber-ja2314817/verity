"""The benchmark run by scripts/run_eval.py: running claims, stopping and continuing, publishing.
Scoring is in test_eval_scoring.py. All models, searches and results here are fakes."""

import asyncio
import json
import sys
from pathlib import Path

import pytest
from conftest import FakeLLM, FakeSearch, raw_result

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

import run_eval as cli  # noqa: E402
from bench import claims as cl  # noqa: E402
from bench import report, runfile, runner  # noqa: E402

from app.config import Settings  # noqa: E402
from app.events import EventBus  # noqa: E402
from app.pipeline.orchestrator import Deps  # noqa: E402
from app.schemas import (  # noqa: E402
    EvidenceAssessment,
    PlannedQuery,
    QueryPlan,
    SourceAssessment,
    VerdictAnswer,
)
from app.search import IngestError, Search  # noqa: E402
from app.store import Store  # noqa: E402

FAST, JUDGE = "nvidia/fast", "nvidia/judge"
QUOTE = "Water boils at one hundred degrees Celsius at sea level."
PAGE = f"Intro. {QUOTE} More text."
GOLD = "https://gold.org/boiling"
ITEM = {"id": "c01", "claim": "Water boils at 100 C at sea level.", "label": "TRUE",
        "set": "core", "kind": "simple", "label_status": "one_person",
        "evidence_url": GOLD}  # fmt: skip


def settings(**kw) -> Settings:
    base = {"model_fast": FAST, "model_judge": JUDGE, "nebius_api_key": "k", "tavily_api_key": "t"}
    return Settings(_env_file=None, **base | kw)


@pytest.fixture
def deps(tmp_path, fake_llm: FakeLLM) -> Deps:
    search = FakeSearch(default=[raw_result("https://a.org/x", PAGE, 0.9)], page=PAGE)
    return Deps(settings=settings(), llm=fake_llm, search=search, store=Store(tmp_path),
                events=EventBus(), semaphore=asyncio.Semaphore(1),
                today=lambda: "2026-10-23")  # fmt: skip


def v(label, ids=(1,), queries=()):
    return VerdictAnswer(
        words="supported", reader_concludes="r", left_out="", then_concludes="the same",
        label=label, confidence=80, explanation="e", cited_source_ids=list(ids),
        missing_evidence_queries=list(queries),
    )  # fmt: skip


def assessment(stance="supports", source_id=1):
    return EvidenceAssessment(
        items=[SourceAssessment(source_id=source_id, stance=stance, quote=QUOTE, note="n")]
    )


def queue_plan(llm: FakeLLM, *queries: str):
    planned = [PlannedQuery(query=q, intent="neutral") for q in queries or ["boiling point"]]
    llm.queue("plan_queries[claim 1]", QueryPlan(queries=planned))


def queue_shared(llm: FakeLLM, stance="supports"):
    queue_plan(llm)
    llm.queue("assess_evidence[claim 1]", assessment(stance))


def steps(llm: FakeLLM) -> list[str]:
    return [c["step"] for c in llm.calls]


# ---------------------------------------------------------------- one claim


async def test_single_and_jury_share_evidence(deps, fake_llm):
    queue_shared(fake_llm)
    fake_llm.queue("verdict_draft[claim 1]", v("TRUE"), v("TRUE"))
    fake_llm.queue("verdict_jury[claim 1]", v("TRUE"))
    single, jury = await runner.evaluate(ITEM, "search", ["single", "jury"], deps)
    assert single["predicted"] == jury["predicted"] == "TRUE"
    assert single["agreed"] is None and jury["agreed"] is True and jury["debated"] is False
    assert steps(fake_llm).count("plan_queries[claim 1]") == 1  # shared steps ran once
    assert steps(fake_llm).count("assess_evidence[claim 1]") == 1
    drafts = {c["model"] for c in fake_llm.calls if c["step"] == "verdict_draft[claim 1]"}
    assert drafts == {FAST}
    assert single["model_calls"] == 3 and jury["model_calls"] == 4
    assert single["evidence"] == [{"url": "https://a.org/x", "stance": "supports",
                                   "verified": True, "quote": QUOTE, "context": ""}]  # fmt: skip


async def test_records_hold_no_label(deps, fake_llm):
    """Labels are applied when a run is scored, so a corrected label needs no new run."""
    queue_shared(fake_llm)
    fake_llm.queue("verdict_draft[claim 1]", v("TRUE"))
    [r] = await runner.evaluate(ITEM, "search", ["single"], deps)
    assert not {"label", "expected", "correct", "exact"} & set(r)


async def test_jury_disagreement_uses_final_ruling_and_its_new_evidence(deps, fake_llm):
    deps.search.results["more"] = [raw_result("https://b.org/y", PAGE)]
    queue_shared(fake_llm)
    fake_llm.queue("verdict_draft[claim 1]", v("TRUE", queries=["more"]))
    fake_llm.queue("verdict_jury[claim 1]", v("FALSE"))
    fake_llm.queue("debate_assess[claim 1]", assessment("refutes", source_id=2))
    fake_llm.queue("final_ruling[claim 1]", v("TRUE"))
    [r] = await runner.evaluate(ITEM, "search", ["jury"], deps)
    assert r["predicted"] == "TRUE" and r["agreed"] is False and r["debated"] is True
    assert [e["url"] for e in r["evidence"]] == ["https://a.org/x", "https://b.org/y"]


async def test_no_usable_evidence_settles_without_verdict(deps, fake_llm):
    queue_shared(fake_llm, stance="irrelevant")
    out = await runner.evaluate(ITEM, "search", ["single", "jury"], deps)
    assert [r["predicted"] for r in out] == ["UNVERIFIED", "UNVERIFIED"]
    assert not any("verdict" in s for s in steps(fake_llm))


async def test_errors_are_recorded_not_raised(deps, fake_llm):
    fake_llm.queue("plan_queries[claim 1]", RuntimeError("api down"))
    out = await runner.evaluate(ITEM, "search", ["single", "jury"], deps)
    assert [r["mode"] for r in out] == ["single", "jury"]
    assert all("api down" in r["error"] and r["predicted"] is None for r in out)


# ---- the gold run


async def test_gold_run_judges_the_evidence_page_without_searching(deps, fake_llm):
    fake_llm.queue("assess_evidence[claim 1]", assessment())
    fake_llm.queue("verdict_draft[claim 1]", v("TRUE"), v("TRUE", queries=["more"]))
    fake_llm.queue("verdict_jury[claim 1]", v("UNVERIFIED", queries=["even more"]))
    fake_llm.queue("final_ruling[claim 1]", v("TRUE"))
    single, jury = await runner.evaluate(ITEM, "gold", ["single", "jury"], deps)
    assert single["predicted"] == jury["predicted"] == "TRUE"
    assert single["run"] == "gold" and [e["url"] for e in jury["evidence"]] == [GOLD]
    assert deps.search.queries == []  # not even in the jury's extra round
    assert "plan_queries[claim 1]" not in steps(fake_llm)


async def test_gold_page_text_is_kept_between_runs(deps, fake_llm):
    for _ in range(2):
        fake_llm.queue("assess_evidence[claim 1]", assessment())
        fake_llm.queue("verdict_draft[claim 1]", v("TRUE"))
        await runner.evaluate(ITEM, "gold", ["single"], deps)
    assert deps.search.extracted == [GOLD]


async def test_unreadable_gold_page_is_left_out_not_a_miss(deps, fake_llm):
    tries = []

    async def broken(url):
        tries.append(url)
        raise IngestError("Could not read that page.")

    deps.search.extract_url = broken
    out = await runner.evaluate(ITEM, "gold", ["single", "jury"], deps)
    assert len(tries) == 2 and all(r["skipped"] and "error" not in r for r in out)
    assert runner.pending_units([ITEM], ["single", "jury"], True, out) == [(ITEM, "search")]


# ---- cost and credits, with the app's real search client


class FakeTavily:
    def __init__(self, url="https://a.org/x"):
        self.calls = 0
        self.url = url

    async def search(self, query, **_):
        self.calls += 1
        return {"results": [{"url": self.url, "title": "T", "content": PAGE, "score": 0.9}]}

    async def extract(self, urls, **_):
        return {"results": [{"url": urls[0], "raw_content": PAGE}], "failed_results": []}


async def run_costs(deps, fake_llm, **kw):
    queue_plan(fake_llm, "q1", "q2", "q3")
    fake_llm.queue("assess_evidence[claim 1]", assessment())
    fake_llm.queue("verdict_draft[claim 1]", v("UNVERIFIED"), v("UNVERIFIED", queries=["q4"]))
    fake_llm.queue("verdict_jury[claim 1]", v("UNVERIFIED"))
    return await runner.evaluate(ITEM, "search", ["single", "jury"], deps, **kw)


async def test_search_is_part_of_the_cost(deps, fake_llm):
    deps.search = Search("t", deps.store, client=FakeTavily())
    single, jury = await run_costs(deps, fake_llm)
    assert single["search_credits"] == 3 and single["search_cost_usd"] == pytest.approx(0.024)
    assert jury["search_credits"] == 4  # its extra round searched once more
    # Each credit is billed once: the shared searches on the first record.
    assert [r["billed_credits"] for r in (single, jury)] == [3, 1]
    assert [r["searches"] for r in (single, jury)] == [3, 1]
    # FakeLLM reports no token use, so the model cost is unknown and the total is too.
    assert single["model_cost_usd"] is None and single["cost_usd"] is None


async def test_benchmark_searches_are_fresh_unless_asked(deps, fake_llm):
    tavily = FakeTavily()
    deps.search = Search("t", deps.store, client=tavily)
    await run_costs(deps, fake_llm)
    again = await run_costs(deps, fake_llm)
    assert tavily.calls == 8 and [r["searches_cached"] for r in again] == [0, 0]
    reused = await run_costs(deps, fake_llm, fresh=False)
    assert tavily.calls == 8 and [r["searches_cached"] for r in reused] == [3, 1]
    assert [r["billed_credits"] for r in reused] == [0, 0]


def test_an_evidence_page_run_is_not_counted_as_cached(capsys):
    def record(run, searches, cached):
        return {"run": run, "searches": searches, "searches_cached": cached}

    fresh = [record("gold", 2, 2), record("search", 3, 0)]
    cli.finish({"sets": {}}, {}, fresh, 0.008)
    assert "from the cache" not in capsys.readouterr().out
    cli.finish({"sets": {}}, {}, [*fresh, record("search", 3, 1)], 0.008)
    assert "1 of 6 searches came from the cache" in capsys.readouterr().out


async def test_gold_page_costs_a_fifth_of_a_credit(deps, fake_llm):
    deps.search = Search("t", deps.store, client=FakeTavily())
    fake_llm.queue("assess_evidence[claim 1]", assessment())
    fake_llm.queue("verdict_draft[claim 1]", v("TRUE"))
    [r] = await runner.evaluate(ITEM, "gold", ["single"], deps)
    assert r["billed_credits"] == 0.2 and r["searches"] == 0


@pytest.mark.parametrize(
    "url, own",
    [
        ("https://github.com/someone/verity/blob/main/eval/claims_tough.jsonl", True),
        ("https://raw.githubusercontent.com/x/Verity/Dev/eval/labeling/ai_check.jsonl", True),
        ("https://github.com/x/verity/commit/de8aa8a", True),
        ("https://github.com/x/verity", True),
        ("https://verity-three.vercel.app/check/abc", True),
        ("https://github.com/x/verity-fork/blob/main/eval/claims_hard.jsonl", True),
        ("https://github.com/x/fork/blob/main/eval/labeling/ai_check.jsonl", True),
        ("https://web.archive.org/web/2026/https://github.com/x/y/blob/z/eval/claims.jsonl", True),
        ("https://github.com/x/verity-tools/blob/main/README.md", False),
        ("https://example.com/verity/eval/claims.jsonl", False),
        ("https://www.verity.com/news", False),
        ("not a url", False),
    ],
)
def test_which_pages_are_our_own(url, own):
    assert runner.is_own_test_set(url) is own


async def test_our_own_test_set_is_never_a_source(deps, fake_llm):
    url = "https://github.com/someone/verity/blob/main/eval/labeling/ai_check.jsonl"
    deps.search = Search("t", deps.store, client=FakeTavily(url))
    queue_plan(fake_llm)
    [r] = await runner.evaluate(ITEM, "search", ["single"], deps)
    assert r["evidence"] == [] and r["predicted"] == "UNVERIFIED"


# ---------------------------------------------------------------- many claims


def rec(id_, mode, predicted, run="search", **kw):
    base = {"id": id_, "run": run, "mode": mode, "predicted": predicted, "error": None,
            "evidence": [], "cost_usd": 0.03, "model_cost_usd": 0.01, "search_cost_usd": 0.02,
            "search_credits": 2.5, "duration_s": 2.0, "agreed": True, "debated": False}  # fmt: skip
    return base | kw


def test_pending_units():
    a, b = ITEM, ITEM | {"id": "c02"}
    modes = ["single", "jury"]
    assert runner.pending_units([a], modes, True, []) == [(a, "search"), (a, "gold")]
    records = [rec("c01", "single", "TRUE"), rec("c01", "jury", "TRUE"),
               rec("c02", "single", "TRUE"), rec("c02", "jury", None, error="boom")]  # fmt: skip
    # c02 runs again in both modes: a pair must be judged on the same evidence.
    assert runner.pending_units([a, b], modes, False, records) == [(b, "search")]
    assert runner.pending_units([a | {"evidence_url": None}], modes, True, []) == [
        (a | {"evidence_url": None}, "search")
    ]


async def test_run_all_stops_when_everything_fails(deps, fake_llm):
    fake_llm.queue("plan_queries[claim 1]", *[RuntimeError("no credit")] * 20)
    units = [(ITEM | {"id": f"c{i}"}, "search") for i in range(20)]
    records = await runner.run_all(units, ["single"], deps, concurrency=1)
    assert len(records) == runner.MAX_FAILED_IN_A_ROW


def test_estimate_credits():
    units = [(ITEM, "search")] * 10 + [(ITEM, "gold")] * 10
    assert runner.estimate_credits(units, ["single", "jury"], settings()) == (32.0, 52.0)
    assert runner.estimate_credits(units, ["single"], settings()) == (32.0, 32.0)
    advanced = settings(tavily_search_depth="advanced")
    assert runner.estimate_credits(units[:10], ["jury"], advanced) == (60.0, 100.0)


# ---------------------------------------------------------------- claim files


def test_the_repo_claim_files_are_valid():
    claims = cl.load_sets(cl.SETS)
    assert {c["set"] for c in claims} == set(cl.SETS)
    assert all(c["evidence_url"].startswith("https://") for c in claims)


def test_practice_claims_are_not_benchmark_claims():
    """Prompts are tuned on them, so a shared claim or page would inflate the score."""
    path = cl.EVAL_DIR / "practice" / "claims_practice.jsonl"
    practice = cl.load_sets({"practice": path})
    benchmark = cl.load_sets(cl.SETS)
    for key in ("id", "claim", "evidence_url"):
        assert not {c[key] for c in practice} & {c[key] for c in benchmark}
    assert "practice" not in cl.SETS  # so its results are never published


@pytest.mark.parametrize(
    "line, message",
    [('{"id": "a", "claim": "x"}', 'needs "label"'),
     ('{"id": "a", "claim": "x", "label": "MAYBE"}', 'needs "label"'),
     ('{"id": "a", "claim": " ", "label": "TRUE"}', 'needs "claim"'),
     ('{"id": "a", "claim": "x", "label": "TRUE", "label_status": "fine"}', "label_status"),
     ("not json", "not valid JSON"), ("", "no claims")],
)  # fmt: skip
def test_bad_claim_files_are_refused(tmp_path, line, message):
    path = tmp_path / "c.jsonl"
    path.write_text(line + "\n")
    with pytest.raises(ValueError, match=message):
        cl.load_set("x", path)


def test_an_id_used_in_two_sets_is_refused(tmp_path):
    path = tmp_path / "c.jsonl"
    path.write_text('{"id": "a", "claim": "x", "label": "UNVERIFIED"}\n')
    assert cl.load_set("x", path)[0] == {
        "id": "a", "claim": "x", "label": "UNVERIFIED", "set": "x", "kind": "simple",
        "label_status": "one_person",
    }  # fmt: skip
    with pytest.raises(ValueError, match="used twice: a"):
        cl.load_sets({"x": path, "y": path})


# ---------------------------------------------------------------- summary and publishing

HEADER = {"date": "2026-12-22", "models": {"fast": FAST, "judge": JUDGE}, "search": "web",
          "fresh": True, "modes": ["jury", "single"]}  # fmt: skip
OLD = {
    "single": {"n": 46, "errors": 0, "correct": 44, "accuracy": 0.9565, "avg_cost_usd": 0.0007},
    "jury": {"n": 46, "errors": 0, "correct": 46, "accuracy": 1.0, "avg_cost_usd": 0.0041},
    "n": 46, "claims_total": 46, "date": "2026-11-03", "models": {"fast": "f", "judge": "j"},
    "rule": "old rule", "description": "46 human-labeled claims",
}  # fmt: skip


def tough(n=20, checked=0):
    status = ["two_people_agree"] * checked + ["one_person"] * (n - checked)
    return [ITEM | {"id": f"t{i}", "set": "tough", "label_status": status[i]} for i in range(n)]


def both(claims, **kw):
    return [rec(c["id"], m, "TRUE", **kw) for c in claims for m in ("single", "jury")]


def test_build_summary():
    claims = tough(4, checked=3)
    records = both(claims)
    records[0]["predicted"] = "FALSE"
    s = report.build_summary(records, claims, HEADER)["sets"]["tough"]
    assert s["date"] == "2026-12-22" and s["n"] == s["claims_total"] == 4
    assert s["single"]["exact"] == 3 and s["jury"]["exact"] == 4
    assert s["paired"]["exact"]["jury_only"] == 1
    assert s["labels"] == {"total": 4, "checked_by_two": 3, "one_person": 1,
                           "two_people_agree": 3, "decided_after_dispute": 0}  # fmt: skip


def reason(claims, records, name="tough", **header):
    summary = report.build_summary(records, claims, HEADER | header)
    return report.skip_reason(name, summary["sets"]["tough"], HEADER | header)


def test_only_complete_clean_runs_are_published():
    claims = tough(20)
    full = both(claims)
    assert reason(claims, full) is None
    assert "19 of 20 claims" in reason(claims, full[:-2])  # not finished, or --limit
    assert "0 of 20" in reason(claims, full[::2])  # the jury did not run
    assert "0 of 20" in reason(claims, [])
    assert "--search news" in reason(claims, full, search="news")
    assert "cached searches" in reason(claims, full, fresh=False)
    assert "one mode" in reason(claims, full, modes=["jury"])
    assert "own sets" in reason(claims, full, name="eval/other.jsonl")
    one_error = full[:-1] + [rec("t19", "jury", None, error="x")]
    assert reason(claims, one_error) is None  # 5%
    two_errors = one_error[:-3] + [rec("t18", "jury", None, error="x")] + one_error[-2:]
    assert "2 of 20 claims failed" in reason(claims, two_errors)


def test_publishing_keeps_the_other_sets(tmp_path):
    (tmp_path / "latest.json").write_text(json.dumps(OLD))
    claims = tough(20)
    report.publish(report.build_summary(both(claims), claims, HEADER), ["tough"], tmp_path)
    new = json.loads((tmp_path / "latest.json").read_text())
    assert list(new["sets"]) == ["core", "tough"] and new["headline"] == "tough"
    assert new["sets"]["core"]["jury"] == OLD["jury"]  # the old numbers are untouched
    assert new["sets"]["core"]["date"] == "2026-11-03"
    assert "human-labeled" not in json.dumps(new)
    assert new["rule"] == report.RULE
    text = (tmp_path / "latest.md").read_text()
    assert "## core" in text and "- Labels checked by two people: none (" in text
    assert "## tough" in text and "- Labels checked by two people: 0 of 20 (" in text

    # A later core run replaces only core; the harder set stays the headline.
    core = [c | {"set": "core"} for c in claims]
    later = HEADER | {"date": "2027-01-05"}
    report.publish(report.build_summary(both(core), core, later), ["core"], tmp_path)
    new = json.loads((tmp_path / "latest.json").read_text())
    assert new["headline"] == "tough" and new["sets"]["core"]["date"] == "2027-01-05"
    assert new["sets"]["tough"]["date"] == "2026-12-22"


def test_the_published_file_and_the_placeholder_can_be_upgraded():
    published = json.loads((cl.EVAL_DIR / "results" / "latest.json").read_text())
    upgraded = report.upgrade(published)
    assert set(upgraded["sets"]) <= set(report.SETS) and "core" in upgraded["sets"]
    assert report.upgrade({}) == {"sets": {}}
    assert report.render_markdown({"rule": "r", **upgraded})


# ---------------------------------------------------------------- the command


@pytest.fixture
def bench_dir(tmp_path, monkeypatch, deps):
    """The command with a two-claim tough set, its own results folder and fake services."""
    path = tmp_path / "claims_tough.jsonl"
    cl.write_jsonl(path, [
        {"id": "t01", "claim": ITEM["claim"], "label": "TRUE", "evidence_url": GOLD},
        {"id": "t02", "claim": "Water boils at 90 C at sea level.", "label": "FALSE",
         "evidence_url": GOLD},
    ])  # fmt: skip
    monkeypatch.setitem(cl.SETS, "tough", path)
    monkeypatch.setattr(cli, "RESULTS_DIR", tmp_path / "results")
    monkeypatch.setattr(cli, "load_dotenv", lambda *_: None)
    monkeypatch.setattr(cli, "make_deps", lambda s: deps)
    monkeypatch.chdir(tmp_path)  # no .env here
    for name, value in {"MODEL_FAST": FAST, "MODEL_JUDGE": JUDGE, "NEBIUS_API_KEY": "k",
                        "TAVILY_API_KEY": "t"}.items():  # fmt: skip
        monkeypatch.setenv(name, value)
    return tmp_path


def queue_claims(llm: FakeLLM, *labels: str):
    """Both modes give the same verdict, one per claim, in order."""
    for label in labels:
        stance = "supports" if label == "TRUE" else "refutes"
        queue_shared(llm, stance)
        llm.queue("verdict_draft[claim 1]", v(label), v(label))
        llm.queue("verdict_jury[claim 1]", v(label))


ARGS = ["--set", "tough", "--no-stages", "--concurrency", "1"]


def run_file(folder: Path) -> Path:
    [path] = (folder / "results").glob("run_*.jsonl")
    return path


def test_a_full_run_is_published(bench_dir, fake_llm, capsys):
    queue_claims(fake_llm, "TRUE", "FALSE")
    assert cli.main(ARGS) == 0
    out = capsys.readouterr().out
    assert "2 claims to check with search" in out and "about 6 to 10 credits" in out
    assert "Published tough" in out and "Labels checked by two people: 0 of 2" in out
    latest = json.loads((bench_dir / "results" / "latest.json").read_text())
    assert latest["sets"]["tough"]["jury"]["exact"] == 2
    lines = runfile.read_jsonl(run_file(bench_dir))
    assert "header" in lines[0] and len(lines) == 5
    assert "TAVILY" not in json.dumps(lines).upper().replace("TAVILY_", "")  # no keys


def test_a_stopped_run_continues(bench_dir, fake_llm, capsys):
    queue_claims(fake_llm, "TRUE")
    fake_llm.queue("plan_queries[claim 1]", RuntimeError("api down"))
    assert cli.main(ARGS) == 0
    out = capsys.readouterr().out
    assert "Not published: tough (2 of" not in out
    assert "1 of 2 claims failed with an error" in out
    assert "To continue" in out and "--resume" in out and "1 parts of the run" in out
    assert not (bench_dir / "results" / "latest.json").exists()

    queue_claims(fake_llm, "FALSE")
    assert cli.main([*ARGS, "--resume", str(run_file(bench_dir))]) == 0
    assert "Published tough" in capsys.readouterr().out
    latest = json.loads((bench_dir / "results" / "latest.json").read_text())
    assert latest["sets"]["tough"]["single"]["n"] == 2
    assert latest["sets"]["tough"]["single"]["errors"] == 0


def test_a_run_that_was_killed_while_writing_continues(bench_dir, fake_llm, capsys):
    queue_claims(fake_llm, "TRUE", "FALSE")
    assert cli.main(ARGS) == 0
    path = run_file(bench_dir)
    whole = path.read_text()
    lines = whole.splitlines(keepends=True)
    path.write_text("".join(lines[:-2]) + lines[-2][:40])  # both results of a claim are lost
    calls = len(fake_llm.calls)
    queue_claims(fake_llm, "FALSE")
    assert cli.main([*ARGS, "--resume", str(path)]) == 0
    assert "Published tough" in capsys.readouterr().out and len(fake_llm.calls) > calls
    assert len(runfile.read_jsonl(path)) == len(lines)
    # Only the end of the last line is missing: nothing is lost and nothing runs again.
    path.write_text(path.read_text().rstrip("\n"))
    calls = len(fake_llm.calls)
    assert cli.main([*ARGS, "--resume", str(path)]) == 0
    assert len(fake_llm.calls) == calls and path.read_text().endswith("}\n")


@pytest.mark.parametrize(
    "change, words",
    [({"env": ("MODEL_JUDGE", "nvidia/other")}, "the models"),
     ({"env": ("QUERIES_PER_CLAIM", "2")}, "the settings in .env"),
     ({"args": ["--reuse-searches"]}, "--reuse-searches"),
     ({"args": ["--stages"]}, "--stages"),
     ({"args": ["--set", "core"]}, "the claims"),
     ({"code": "x"}, "the pipeline code or prompts")],
)  # fmt: skip
def test_different_runs_are_never_mixed(bench_dir, fake_llm, capsys, monkeypatch, change, words):
    queue_claims(fake_llm, "TRUE")
    assert cli.main([*ARGS, "--limit", "1"]) == 0
    assert "not finished: 1 of 2" in capsys.readouterr().out
    before = run_file(bench_dir).read_text()
    if "env" in change:
        monkeypatch.setenv(*change["env"])
    if "code" in change:
        monkeypatch.setattr(runfile, "code_hash", lambda: change["code"])
    args = [*ARGS, *change.get("args", []), "--resume", str(run_file(bench_dir))]
    assert cli.main(args) == 1
    out = capsys.readouterr().out
    assert "Cannot continue this run" in out and words in out
    assert run_file(bench_dir).read_text() == before


def test_corrected_labels_are_applied_to_a_finished_run(bench_dir, fake_llm, capsys, monkeypatch):
    queue_claims(fake_llm, "TRUE", "FALSE")
    assert cli.main(ARGS) == 0
    calls = len(fake_llm.calls)
    path = cl.SETS["tough"]
    items = cl.read_jsonl(path)
    items[1] |= {"label": "MISLEADING", "label_status": "two_people_agree"}
    cl.write_jsonl(path, items)
    monkeypatch.setenv("MODEL_JUDGE", "nvidia/newer")  # nothing runs, so this does not matter
    assert cli.main([*ARGS, "--resume", str(run_file(bench_dir))]) == 0
    tough_set = json.loads((bench_dir / "results" / "latest.json").read_text())["sets"]["tough"]
    assert len(fake_llm.calls) == calls
    assert tough_set["jury"]["exact"] == 1 and tough_set["labels"]["checked_by_two"] == 1
    assert tough_set["models"]["judge"] == JUDGE  # the models that gave the verdicts

    items[1]["claim"] = "Another claim."
    cl.write_jsonl(path, items)
    assert cli.main([*ARGS, "--resume", str(run_file(bench_dir))]) == 1
    assert "the claims" in capsys.readouterr().out


def test_a_run_file_without_a_header_is_refused(bench_dir, capsys):
    old = bench_dir / "run_old.jsonl"
    old.write_text(json.dumps({"id": "t01", "mode": "single", "predicted": "TRUE"}) + "\n")
    assert cli.main([*ARGS, "--resume", str(old)]) == 1
    assert "no header" in capsys.readouterr().out


def test_dry_run_and_missing_keys_write_nothing(bench_dir, capsys, monkeypatch):
    monkeypatch.delenv("NEBIUS_API_KEY")
    assert cli.main(["--set", "tough", "--dry-run"]) == 0
    assert "about 6.4 to 10.4 credits" in capsys.readouterr().out
    assert cli.main(ARGS) == 1
    assert "NEBIUS_API_KEY is not set" in capsys.readouterr().out
    assert not (bench_dir / "results").exists()


@pytest.mark.parametrize(
    "argv, message",
    [(["--concurrency", "0"], "--concurrency must be at least 1"),
     (["--limit", "0"], "--limit must be at least 1"),
     (["--resume", "/nonexistent/run_x.jsonl"], "--resume file not found"),
     (["--claims", "/nonexistent/c.jsonl"], "Claims file not found"),
     (["--modes", "single,both"], "--modes must be"),
     (["--claims", __file__], "Cannot read the claims")],
)  # fmt: skip
def test_bad_arguments_are_refused_before_any_work(argv, message, capsys):
    assert cli.main(argv) == 1
    assert message in capsys.readouterr().out


def test_chosen_sets(tmp_path):
    def chosen(*argv):
        return list(cli.chosen_sets(cli.parse_args(list(argv))))

    assert chosen() == ["core"]
    assert chosen("--set", "tough", "--set", "hard") == ["hard", "tough"]
    assert chosen("--set", "all") == ["core", "hard", "tough"]
    assert chosen("--claims", str(cl.SETS["hard"])) == ["hard"]
    assert chosen("--claims", str(tmp_path / "core.jsonl")) == [str(tmp_path / "core.jsonl")]
