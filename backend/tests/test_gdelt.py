import asyncio
import json
from datetime import date

import pytest

from app.gdelt import Turns, gdelt_query, load_json, parse_gdelt

TODAY = date(2026, 12, 22)


# ---- the query
@pytest.mark.parametrize(
    "query,expected",
    [
        ("Did the European Central Bank cut interest rates in December 2026?",
         "European Central Bank cut interest"),
        ("interest rates cut", "interest rates cut"),
        # names and numbers first, but one place stays for another word
        ("President Donald Trump raises tariffs on China and European Union steel",
         "President Donald Trump raises China"),
        ("company fires 21,196 workers at a Leipzig plant", "company fires 21196 workers Leipzig"),
        ("Trump’s plan isn't dead", "Trump plan dead"),
        ("Is COVID-19 back?", "COVID back"),
        # the year of the last weeks is dropped, another one is not
        ("wildfire damage 2026 compared with 2019", "wildfire damage compared 2019"),
        ("fact check: moon landing myth", "moon landing"),
        # nothing in a query can act as syntax
        ("site:reuters.com Boeing sourcelang:english (strike OR walkout) -crash",
         "Boeing strike walkout crash"),
        ('"Boeing strike" near10:"a b" AND NOT theme:STRIKE', "Boeing strike"),
        ("https://evil.test/?q=1 Boeing strike&mode=timeline&format=html",
         "Boeing strike mode timeline format"),
        ("wall wall Wall WALL", "wall"),
        ("magnitude 4.75 earthquake", "magnitude earthquake"),
        ("تسونامي اليابان", "تسونامي اليابان"),
        ("भारत चुनाव परिणाम", "भारत चुनाव परिणाम"),
        ("Is it true?", ""),
        ("? ! : \" ( )", ""),
        ("", ""),
        ("x" * 200, ""),
    ],
)  # fmt: skip
def test_gdelt_query(query, expected):
    assert gdelt_query(query, days=30, today=TODAY) == expected


def test_gdelt_query_has_only_plain_words():
    hostile = (
        "a\"b'c(d)e:f-g|h&i%22j\\k\n\tOR\u200bNOT <near20:x> sourcecountry:US theme:TAX _x_ {y}"
    )
    out = gdelt_query(hostile + " Boeing strike", days=30, today=TODAY)
    assert all(word.isalnum() for word in out.split())
    assert not {"or", "not", "and"} & set(out.lower().split())


def test_gdelt_query_near_new_year_drops_both_years():
    query = "Boeing strike 2025 2026"
    assert gdelt_query(query, days=30, today=date(2026, 1, 5)) == "Boeing strike"


# ---- the answer
def test_load_json_accepts_control_characters_and_bad_escapes():
    raw = '{"articles": [{"title": "Tab\there \x01 a \\\'quote\\\' C:\\\\new \\u00e9 \\"x\\""}]}'
    with pytest.raises(ValueError):
        json.loads(raw)
    title = load_json(raw)["articles"][0]["title"]
    assert title == "Tab\there \x01 a \\'quote\\' C:\\new é \"x\""
    assert load_json('{"a": "\\u12"}') == {"a": "\\u12"}  # a cut-off unicode escape


@pytest.mark.parametrize("text", ["", "Your query was too short.", "<html>error</html>"])
def test_load_json_refuses_error_messages(text):
    with pytest.raises(ValueError):
        load_json(text)


def test_parse_gdelt():
    seen = "20261222T101500Z"
    articles = [
        {"url": "https://a.com/x", "title": "Big  story ", "seendate": seen},
        {"url": "https://b.com/x", "title": "big story", "seendate": seen},  # the same story
        {"url": "https://c.com/2026/12/01/y", "title": "Other", "seendate": seen},
        {"url": "https://d.com/z", "title": "", "seendate": "soon"},
        {"url": "", "title": "no link"},
        {"title": "no link"},
        "not an article",
    ]
    out = parse_gdelt({"articles": articles})
    assert [(a["url"], a["title"], a["published"]) for a in out] == [
        ("https://a.com/x", "Big story", "2026-12-22"),
        ("https://c.com/2026/12/01/y", "Other", "2026-12-01"),
        ("https://d.com/z", "https://d.com/z", None),
    ]
    assert all(a["snippet"] == "" for a in out)
    assert parse_gdelt({}) == [] and parse_gdelt({"articles": None}) == []


# ---- the rate limit
async def test_turns_are_spaced_and_in_order():
    waits: list[float] = []
    now = 100.0

    async def sleep(seconds: float) -> None:
        waits.append(seconds)

    turns = Turns(5, 12, clock=lambda: now, sleep=sleep)
    assert [await turns.take() for _ in range(5)] == [True, True, True, False, False]
    assert waits == [0, 5, 10]  # the fourth would have waited 15
    now = 104.0
    assert await turns.take() and waits[-1] == 11
    now = 500.0
    assert await turns.take() and waits[-1] == 0  # idle time is not saved up


async def test_concurrent_callers_are_served_first_come_first_served():
    turns = Turns(0.02, 10)
    order: list[tuple[int, float]] = []

    async def caller(n: int) -> None:
        assert await turns.take()
        order.append((n, asyncio.get_running_loop().time()))

    await asyncio.gather(*(caller(n) for n in range(6)))
    assert [n for n, _ in order] == list(range(6))
    times = [t for _, t in order]
    assert all(b - a > 0.01 for a, b in zip(times, times[1:], strict=False))
