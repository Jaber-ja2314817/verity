"""The two-person labelling tool, scripts/labels.py. All names and answers here are made up."""

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import labels as lab  # noqa: E402
from bench import claims as cl  # noqa: E402

CORE = [
    {"id": "c01", "claim": "Sound cannot travel through a vacuum.", "label": "TRUE",
     "evidence_url": "https://secret.example/1"},
    {"id": "c02", "claim": "Bats are blind.", "label": "FALSE",
     "evidence_url": "https://secret.example/2"},
]  # fmt: skip
TOUGH = [
    {"id": "t01", "claim": "</script><script>alert(1)</script> | é", "label": "MISLEADING",
     "kind": "near_miss", "evidence_url": "https://secret.example/3",
     "evidence_note": "Our own note."},
    {"id": "t02", "claim": "Dogs were first domesticated in East Asia.", "label": "UNVERIFIED",
     "kind": "open_question", "evidence_url": "https://secret.example/4"},
]  # fmt: skip


@pytest.fixture
def folder(tmp_path, monkeypatch):
    """Two small claim files in place of the real ones."""
    paths = {"core": tmp_path / "claims.jsonl", "tough": tmp_path / "claims_tough.jsonl"}
    cl.write_jsonl(paths["core"], CORE)
    cl.write_jsonl(paths["tough"], TOUGH)
    for module in (cl, lab):
        monkeypatch.setattr(module, "SETS", paths)
    monkeypatch.setattr(lab, "OUT_DIR", tmp_path / "labeling")
    return tmp_path


def person(folder: Path, who: str, *labels: str, **changes) -> str:
    """An exported file with these labels for c01, c02, t01, t02."""
    claims = cl.load_sets(lab.SETS)
    answers = {
        lab.claim_key(c): {"label": label, "link": "", "note": f"by {who}", "at": "2026"}
        for c, label in zip(claims, labels, strict=False)
    }
    data = {"version": lab.claims_version(claims), "name": who, "answers": answers} | changes
    path = folder / f"labels_{len(list(folder.glob('labels_*')))}.json"
    path.write_text(json.dumps(data))
    return str(path)


def disputes(folder: Path) -> list[dict]:
    return json.loads((folder / "labeling" / "disputes.json").read_text())["claims"]


def decide(folder: Path, **decisions) -> str:
    path = folder / "labeling" / "disputes.json"
    data = json.loads(path.read_text())
    for entry in data["claims"]:
        entry["decision"] = decisions.get(entry["id"], entry["decision"])
    path.write_text(json.dumps(data))
    return str(path)


def read(name: str) -> dict[str, dict]:
    return {c["id"]: c for c in cl.read_jsonl(lab.SETS[name])}


# ---- make


def test_the_page_gives_nothing_away(folder):
    assert lab.main(["make"]) == 0
    page = (folder / "labeling" / "label.html").read_text()
    for item in CORE + TOUGH:
        for key in ("id", "evidence_url", "evidence_note", "kind"):
            assert item.get(key, "secret.example") not in page
    data = json.loads(page.split('id="data">')[1].split("</script>")[0])
    assert set(data) == {"version", "claims"}
    assert all(set(c) == {"key", "text"} for c in data["claims"])
    assert {c["text"] for c in data["claims"]} == {c["claim"] for c in CORE + TOUGH}
    keys = [c["key"] for c in data["claims"]]
    assert keys == sorted(keys)  # by hash, not in the order of our files


def test_a_claim_cannot_break_out_of_the_page(folder):
    lab.main(["make"])
    page = (folder / "labeling" / "label.html").read_text()
    assert "<script>alert" not in page and "\\u003cscript>alert(1)" in page
    assert page.count("</script>") == 2  # the data and the code


def test_the_page_loads_nothing_from_elsewhere():
    page = lab.TEMPLATE.read_text()
    assert "default-src 'none'" in page
    assert not [w for w in ("src=", "href=", "@import", "url(", "fetch(") if w in page]
    assert "innerHTML" not in page


def test_people_and_models_use_the_same_definitions():
    """Change the label texts in the prompt and on the page together, never only one of them."""
    prompt = " ".join((ROOT / "backend/app/prompts/verdict.md").read_text().split())
    page = lab.TEMPLATE.read_text()
    for same in (
        "clearly support",
        "one of the facts",
        "is outdated or leaves out something, so that an ordinary reader concludes something",
    ):
        assert same in prompt and same in page


def test_the_real_claims_make_a_page_without_labels(tmp_path):
    claims = cl.load_sets(cl.SETS)
    page = lab.make_page(claims)
    data = json.loads(page.split('id="data">')[1].split("</script>")[0])
    assert len(data["claims"]) == len(claims)
    assert not any(c["evidence_url"] in page for c in claims)
    assert not any(c["evidence_note"] in page for c in claims if c.get("evidence_note"))
    assert not any(c["kind"] in page for c in claims if "_" in c["kind"])


# ---- compare


def test_kappa():
    # 20 yes/yes, 5 yes/no, 10 no/yes, 15 no/no: observed 0.7, chance 0.5, kappa 0.4.
    pairs = [("y", "y")] * 20 + [("y", "n")] * 5 + [("n", "y")] * 10 + [("n", "n")] * 15
    assert lab.cohens_kappa(pairs) == 0.4
    assert lab.cohens_kappa([("a", "a"), ("b", "b")]) == 1.0
    assert lab.cohens_kappa([("a", "b"), ("b", "a")]) == -1.0
    assert lab.cohens_kappa([("a", "a"), ("a", "b")]) == 0.0  # one never varies: chance level
    assert lab.cohens_kappa([]) is None
    assert lab.cohens_kappa([("a", "a")] * 3) is None  # one label only: not defined


def test_compare(folder, capsys):
    a = person(folder, "Ann", "TRUE", "FALSE", "MISLEADING", "UNSURE")
    b = person(folder, "Bob", "TRUE", "MISLEADING", "FALSE", "UNVERIFIED")
    assert lab.main(["compare", a, b]) == 0
    report = (folder / "labeling" / "agreement.md").read_text()
    # Same label on c01 only. Kappa on the three claims both were sure of:
    # observed 1/3, chance (TRUE 1*1 + FALSE 1*1 + MISLEADING 1*1) / 9 = 1/3, so 0.
    assert "| All | 4 | 1 | 25% | 0.00 |" in report
    assert "| core | 2 | 1 | 50% |" in report and "| open_question | 1 | 0 | 0% |" in report
    assert "A: 1, B: 0" in report and "two people differ: 3" in report
    assert "\\| é" in report  # a claim cannot break the table
    assert "Ann" not in report and "Bob" not in report
    assert "3 claims need a decision" in capsys.readouterr().out
    assert [d["id"] for d in disputes(folder)] == ["c02", "t01", "t02"]
    assert all(d["decision"] is None for d in disputes(folder))


def test_both_outvote_our_label(folder):
    a = person(folder, "Ann", "TRUE", "MISLEADING", "MISLEADING", "UNVERIFIED")
    b = person(folder, "Bob", "TRUE", "MISLEADING", "MISLEADING", "UNVERIFIED")
    assert lab.main(["compare", a, b]) == 0
    [d] = disputes(folder)
    assert (d["id"], d["current"], d["decision"]) == ("c02", "FALSE", "MISLEADING")
    assert (
        "Both give another label than the one we have: 1"
        in (folder / "labeling" / "agreement.md").read_text()
    )
    # No third person needed.
    assert lab.main(["apply", a, b]) == 0
    assert read("core")["c02"] == CORE[1] | {
        "label": "MISLEADING", "label_status": "two_people_agree", "previous_label": "FALSE",
    }  # fmt: skip


def test_comparing_again_keeps_decisions(folder):
    a = person(folder, "Ann", "TRUE", "FALSE", "MISLEADING", "UNVERIFIED")
    b = person(folder, "Bob", "TRUE", "FALSE", "FALSE", "TRUE")
    lab.main(["compare", a, b])
    decide(folder, t01="FALSE")
    lab.main(["compare", a, b])
    assert {d["id"]: d["decision"] for d in disputes(folder)} == {"t01": "FALSE", "t02": None}


# ---- apply


def test_apply_refuses_while_a_dispute_is_open(folder, capsys):
    a = person(folder, "Ann", "TRUE", "FALSE", "MISLEADING", "UNVERIFIED")
    b = person(folder, "Bob", "TRUE", "FALSE", "FALSE", "UNSURE")
    before = read("tough")
    assert lab.main(["apply", a, b]) == 1
    assert "2 claims still need a third person: t01, t02" in capsys.readouterr().out
    lab.main(["compare", a, b])
    assert lab.main(["apply", a, b, "--decisions", decide(folder, t01="FALSE")]) == 1
    assert "1 claims still need a third person: t02" in capsys.readouterr().out
    assert lab.main(["apply", a, b, "--decisions", decide(folder, t02="maybe")]) == 1
    assert '"decision" must be one of' in capsys.readouterr().out
    assert read("tough") == before


def test_apply_writes_the_final_labels(folder, capsys):
    a = person(folder, "Ann", "TRUE", "FALSE", "MISLEADING", "UNVERIFIED")
    b = person(folder, "Bob", "TRUE", "FALSE", "FALSE", "UNSURE")
    lab.main(["compare", a, b])
    decisions = decide(folder, t01="FALSE", t02="UNVERIFIED")
    for _ in range(2):  # a second time changes nothing
        assert lab.main(["apply", a, b, "--decisions", decisions]) == 0
        assert read("core")["c01"] == CORE[0] | {"label_status": "two_people_agree"}
        t01, t02 = read("tough").values()
        assert t01["label"] == "FALSE" and t01["previous_label"] == "MISLEADING"
        assert t01["label_status"] == "decided_after_dispute"
        assert t02 == TOUGH[1] | {"label_status": "decided_after_dispute"}
    assert "t01 MISLEADING -> FALSE" in capsys.readouterr().out
    checks = cl.label_checks(cl.load_sets(lab.SETS))
    assert checks["checked_by_two"] == checks["total"] == 4


@pytest.mark.parametrize(
    "second, message",
    [({"name": " ann "}, "same name"),
     ({"name": "Bob", "version": "x"}, "other claims"),
     ({"name": "Bob", "answers": {}}, "4 claims have no answer"),
     ({"name": "Bob", "answers": {"k": {"label": "yes"}}}, "not a label"),
     ({"name": ""}, "not a file exported")],
)  # fmt: skip
def test_bad_pairs_are_refused(folder, capsys, second, message):
    labels = ("TRUE", "FALSE", "MISLEADING", "UNVERIFIED")
    a, b = person(folder, "Ann", *labels), person(folder, "Zoe", *labels, **second)
    for command in ("compare", "apply"):
        assert lab.main([command, a, b]) == 1
        assert message in capsys.readouterr().out
    assert read("core")["c01"] == CORE[0]


def test_one_persons_file_under_two_names_is_refused(folder, capsys):
    a = person(folder, "Ann", "TRUE", "FALSE", "MISLEADING", "UNVERIFIED")
    data = json.loads(Path(a).read_text()) | {"name": "Bob"}
    b = folder / "labels_copy.json"
    b.write_text(json.dumps(data))
    assert lab.main(["compare", a, str(b)]) == 1
    assert "very same answers" in capsys.readouterr().out


def test_claim_files_keep_their_format():
    """Applying labels must not rewrite lines it does not change."""
    for path in cl.SETS.values():
        text = path.read_text(encoding="utf-8")
        assert (
            "".join(json.dumps(i, ensure_ascii=False) + "\n" for i in cl.read_jsonl(path)) == text
        )
