import time

import pytest

from app.sentences import sentence_ends


def split(text: str) -> list[str]:
    cuts = [0, *sentence_ends(text), len(text)]
    return [text[a:b].strip() for a, b in zip(cuts, cuts[1:], strict=False) if text[a:b].strip()]


@pytest.mark.parametrize(
    "text, sentences",
    [
        ("It rained. It snowed! Did it? Yes.", ["It rained.", "It snowed!", "Did it?", "Yes."]),
        ("A line\nAnother line\n\n- a list", ["A line", "Another line", "- a list"]),
        ("Completed in 1889. The tower is tall.", ["Completed in 1889.", "The tower is tall."]),
        ("He said: \"It works.\" Nobody agreed.", ["He said: \"It works.\"", "Nobody agreed."]),
        ("the page has no capitals. it goes on here.",
         ["the page has no capitals.", "it goes on here."]),
        ("home\nabout us\nnews", ["home", "about us", "news"]),
        ("All of the results are shown in the table.\nsource: BBC",
         ["All of the results are shown in the table.", "source: BBC"]),
        ("The team won 31. The Reds won 7. May was wet.",
         ["The team won 31.", "The Reds won 7.", "May was wet."]),
        ("It was above 44 °C. All sweated.", ["It was above 44 °C.", "All sweated."]),
        # one sentence each
        ("\"It works!\" the minister said on Friday.", None),
        ("Ships, trains etc. and all buses stopped.", None),
        ("The U.S. Senate met at 5 p.m. on Friday.", None),
        ("Dr. Smith and Mrs. Jones met Sen. Lee in St. Louis on Jan. 5.", None),
        ("Er kam am 5. Mai und am 31. Dezember nach Berlin.", None),
        ("Han kom den 5. mai til Oslo.", None),
        ("The agency said on Friday that it found no proof that\nthe drug works.", None),
        ("It cost 3.5 million and approx. five years.", None),
    ],
)  # fmt: skip
def test_sentences(text, sentences):
    assert split(text) == (sentences or [text])


def test_a_hostile_page_takes_no_time():
    start = time.perf_counter()
    for piece in ("\n", ". ", "a.\n", ".", "\n ", "5. ", "? a"):
        sentence_ends(piece * 200_000)
    assert time.perf_counter() - start < 4
