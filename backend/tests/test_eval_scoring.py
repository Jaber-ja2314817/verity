"""The benchmark's scoring, with values worked out by hand."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

from bench import scoring  # noqa: E402

GOLD = "https://en.wikipedia.org/wiki/Heart"
OTHER = "https://example.org/a"


def claim(id_, label, kind="simple", url=GOLD):
    return {"id": id_, "claim": f"claim {id_}", "label": label, "kind": kind,
            "set": "tough", "label_status": "one_person", "evidence_url": url}  # fmt: skip


def ev(stance, url=OTHER, verified=True):
    return {"url": url, "stance": stance, "verified": verified}


def rec(id_, predicted, *evidence, mode="single", run="search", **kw):
    base = {"id": id_, "run": run, "mode": mode, "predicted": predicted, "error": None,
            "evidence": list(evidence), "model_cost_usd": 0.01, "search_cost_usd": 0.02,
            "cost_usd": 0.03, "search_credits": 3.0, "duration_s": 2.0}  # fmt: skip
    return base | kw


def error(id_, mode="single", run="search"):
    return {"id": id_, "run": run, "mode": mode, "predicted": None, "error": "boom"}


# ---- one verdict


@pytest.mark.parametrize(
    "expected, predicted, exact, lenient",
    [("TRUE", "TRUE", True, True),
     ("TRUE", "MISLEADING", False, False),
     ("TRUE", "UNVERIFIED", False, False),
     ("FALSE", "FALSE", True, True),
     ("FALSE", "MISLEADING", False, True),  # the old rule, only in the lenient score
     ("MISLEADING", "MISLEADING", True, True),
     ("MISLEADING", "FALSE", False, False),  # denies the part that is true
     ("MISLEADING", "TRUE", False, False),
     ("UNVERIFIED", "UNVERIFIED", True, True),  # right, not an abstention
     ("UNVERIFIED", "FALSE", False, False),
     ("TRUE", None, False, False)],
)  # fmt: skip
def test_exact_and_lenient(expected, predicted, exact, lenient):
    assert scoring.is_exact(expected, predicted) is exact
    assert scoring.is_correct(expected, predicted) is lenient


@pytest.mark.parametrize(
    "urls, gold, found",
    [([GOLD], GOLD, "page"),
     (["http://www.en.wikipedia.org/wiki/Heart/?x=1#top"], GOLD, "page"),
     (["https://en.m.wikipedia.org/wiki/Heart"], GOLD, "page"),
     (["https://en.wikipedia.org/wiki/Goldbach's_conjecture"],
      "https://en.wikipedia.org/wiki/Goldbach%27s_conjecture", "page"),
     (["https://de.wikipedia.org/wiki/Herz"], GOLD, "site"),
     ([OTHER], GOLD, "none"),
     ([], GOLD, "none")],
)  # fmt: skip
def test_gold_match(urls, gold, found):
    assert scoring.gold_match(urls, gold) == found


@pytest.mark.parametrize(
    "label, predicted, evidence, stage",
    [
        ("TRUE", "TRUE", [], None),
        # A verified quote pointed the right way, the verdict did not follow it.
        ("TRUE", "UNVERIFIED", [ev("supports")], "judging"),
        ("FALSE", "TRUE", [ev("supports"), ev("refutes")], "judging"),
        ("MISLEADING", "TRUE", [ev("supports"), ev("mixed")], "judging"),
        # The evidence page was there, but no quote from it pointed the right way.
        ("TRUE", "UNVERIFIED", [ev("irrelevant", GOLD)], "reading"),
        ("FALSE", "TRUE", [ev("supports", GOLD)], "reading"),
        # The right quote was dropped because it is not on its page.
        ("FALSE", "UNVERIFIED", [ev("refutes", verified=False)], "reading"),
        # Nothing to work with, as far as we can tell.
        ("TRUE", "UNVERIFIED", [], "search"),
        ("FALSE", "TRUE", [ev("supports")], "search"),
        ("MISLEADING", "TRUE", [ev("supports", "https://de.wikipedia.org/x")], "search"),
        # An unverifiable claim has no page to find: it went wrong in the verdict.
        ("UNVERIFIED", "TRUE", [ev("supports")], "judging"),
        ("UNVERIFIED", "UNVERIFIED", [], None),
        # The lenient score forgives this one, the stages do not.
        ("FALSE", "MISLEADING", [ev("mixed")], "judging"),
    ],
)
def test_every_miss_belongs_to_one_stage(label, predicted, evidence, stage):
    assert scoring.score(rec("a", predicted, *evidence), claim("a", label))["failed_stage"] == stage


def test_a_gold_run_cannot_fail_in_search():
    r = rec("a", "UNVERIFIED", ev("irrelevant", GOLD), run="gold")
    assert scoring.score(r, claim("a", "TRUE"))["failed_stage"] == "reading"
    assert scoring.score(r | {"evidence": []}, claim("a", "TRUE"))["failed_stage"] == "reading"


# ---- statistics


def test_wilson_interval():
    assert scoring.wilson(8, 10) == [0.4902, 0.9433]  # textbook example
    assert scoring.wilson(46, 46) == [0.9229, 1.0]  # 46 / (46 + 1.96^2)
    assert scoring.wilson(44, 46) == [0.8547, 0.988]
    assert scoring.wilson(0, 10) == [0.0, 0.2775]
    assert scoring.wilson(0, 0) is None


def test_mcnemar_exact():
    assert scoring.mcnemar(0, 0) == 1.0
    assert scoring.mcnemar(0, 2) == 0.5  # 2 * 1/4
    assert scoring.mcnemar(3, 3) == 1.0
    assert scoring.mcnemar(1, 8) == scoring.mcnemar(8, 1) == 0.0391  # 2 * (1 + 9) / 512


# ---- one mode on one set


def scored(pairs):
    return [scoring.score(r, c) for r, c in pairs]


@pytest.fixture
def records():
    """Six results and one error. Exact: 3 of 6. Lenient: 4 of 6."""
    return scored([
        (rec("a", "TRUE", ev("supports", GOLD), ev("supports", verified=False)),
         claim("a", "TRUE")),
        (rec("b", "UNVERIFIED", ev("supports"), search_cost_usd=0.08, cost_usd=0.09,
             duration_s=5.0), claim("b", "TRUE")),
        (rec("c", "MISLEADING", ev("mixed", "https://de.wikipedia.org/x")),
         claim("c", "FALSE", "scope")),
        (rec("d", "FALSE", ev("supports")), claim("d", "MISLEADING", "scope")),
        (rec("e", "UNVERIFIED"), claim("e", "UNVERIFIED", "open_question")),
        (rec("f", "FALSE", ev("refutes")), claim("f", "FALSE", "scope")),
        (error("g"), claim("g", "TRUE")),
        (rec("a", "TRUE", ev("supports"), mode="jury"), claim("a", "TRUE")),
    ])  # fmt: skip


def test_mode_metrics(records):
    m = scoring.mode_metrics(records, "single")
    assert (m["n"], m["errors"], m["exact"], m["correct"]) == (6, 1, 3, 4)
    assert m["exact_accuracy"] == 0.5 and m["accuracy"] == 0.6667
    assert m["exact_ci95"] == scoring.wilson(3, 6) and m["ci95"] == scoring.wilson(4, 6)
    # TRUE 1/2, FALSE 1/2, MISLEADING 0/1, UNVERIFIED 1/1
    assert m["macro_accuracy"] == 0.5
    assert m["by_label"]["TRUE"] == {"n": 2, "exact": 1}
    # Only b abstained; e is unverifiable. Five claims could be decided.
    assert m["abstained"] == 1 and m["abstain_rate"] == 0.2
    # Verdicts other than UNVERIFIED: a, c, d, f. Lenient right: a, c, f.
    assert m["accuracy_when_answered"] == 0.75
    assert m["avg_model_cost_usd"] == pytest.approx(0.01)
    assert m["avg_search_cost_usd"] == pytest.approx(0.03)
    assert m["avg_cost_usd"] == pytest.approx(0.04)
    assert m["avg_time_s"] == pytest.approx(2.5)
    assert "agreement_rate" not in m and "gold" not in m


def test_kinds_and_confusion(records):
    m = scoring.mode_metrics(records, "single")
    assert m["by_kind"] == {
        "open_question": {"n": 1, "exact": 1, "correct": 1},
        "scope": {"n": 3, "exact": 1, "correct": 2},
        "simple": {"n": 2, "exact": 1, "correct": 1},
    }
    assert m["confusion"]["FALSE"] == {"TRUE": 0, "FALSE": 1, "MISLEADING": 1, "UNVERIFIED": 0}
    assert m["confusion"]["MISLEADING"]["FALSE"] == 1
    assert sum(n for row in m["confusion"].values() for n in row.values()) == m["n"]


def test_stage_metrics(records):
    s = scoring.mode_metrics(records, "single")["stages"]
    # e is unverifiable, so there are five claims with something to find.
    assert s["search"] == {"n": 5, "page": 1, "site": 1, "none": 3, "no_sources": 1}
    # a, b, c and f had a verified quote pointing to the label; d had none.
    assert s["reading"] == {"n": 5, "right_quote": 4, "quotes": 5, "dropped_quotes": 1}
    # The four above and e. Right: a, e, f.
    assert s["judging"] == {"n": 5, "exact": 3}
    assert s["misses"] == {"search": 1, "reading": 0, "judging": 2}  # d; b and c


def test_misses_always_add_up(records):
    m = scoring.mode_metrics(records, "single")
    stages = m["stages"]
    assert sum(stages["misses"].values()) == m["n"] - m["exact"]
    assert stages["misses"]["judging"] == stages["judging"]["n"] - stages["judging"]["exact"]


def test_unknown_cost_is_left_out_not_invented():
    r = rec("a", "TRUE", mode="jury", model_cost_usd=None, cost_usd=None, agreed=True,
            debated=False)  # fmt: skip
    m = scoring.mode_metrics(scored([(r, claim("a", "TRUE"))]), "jury")
    assert "avg_cost_usd" not in m and m["avg_search_cost_usd"] == 0.02
    assert m["agreement_rate"] == 1.0 and m["debate_rate"] == 0.0


def test_only_errors_gives_no_numbers():
    m = scoring.mode_metrics(scored([(error("a"), claim("a", "TRUE"))]), "single")
    assert m == {"n": 0, "errors": 1, "exact": 0, "correct": 0, "abstained": 0}


def test_gold_run_is_compared_on_the_same_claims():
    a, b, c, d = (claim(x, "TRUE") for x in "abcd")
    records = scored([
        (rec("a", "TRUE"), a), (rec("b", "UNVERIFIED"), b), (rec("c", "TRUE"), c),
        (error("d"), d),
        (rec("a", "TRUE", ev("supports"), run="gold"), a),
        (rec("b", "TRUE", ev("supports"), run="gold"), b),
        ({"id": "c", "run": "gold", "mode": "single", "predicted": None, "skipped": "x"}, c),
        (rec("d", "FALSE", ev("supports"), run="gold"), d),  # its search run failed: not compared
    ])  # fmt: skip
    m = scoring.mode_metrics(records, "single")
    assert m["n"] == 3  # gold results never count in the main score
    g = m["gold"]
    assert (g["n"], g["exact"], g["with_search"]) == (2, 2, 1)
    assert g["page_not_loaded"] == 1 and g["misses"] == {"reading": 0, "judging": 0}


# ---- single against jury


def test_paired_uses_only_claims_both_modes_finished():
    rows = []
    for id_, single, jury in [("a", "TRUE", "TRUE"), ("b", "FALSE", "TRUE"),
                              ("c", "UNVERIFIED", "TRUE"), ("d", "FALSE", "FALSE"),
                              ("e", "TRUE", "FALSE")]:  # fmt: skip
        rows += [(rec(id_, single), claim(id_, "TRUE")),
                 (rec(id_, jury, mode="jury"), claim(id_, "TRUE"))]  # fmt: skip
    rows += [(rec("f", "TRUE"), claim("f", "TRUE")), (error("f", "jury"), claim("f", "TRUE"))]
    p = scoring.paired(scored(rows))
    assert p == {"n": 5, "both": 1, "neither": 1, "single_only": 1, "jury_only": 2, "p_value": 1.0}
    assert scoring.paired(scored(rows[:1])) is None
