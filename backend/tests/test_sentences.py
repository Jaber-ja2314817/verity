import time

import pytest

from app.sentences import doubted_lists, sentence_ends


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
        ("Log in\nThe minister denied it.", ["Log in", "The minister denied it."]),
        ("All of the results are shown in the table.\nsource: BBC",
         ["All of the results are shown in the table.", "source: BBC"]),
        ("The team won 31. The Reds won 7. May was wet.",
         ["The team won 31.", "The Reds won 7.", "May was wet."]),
        ("It was above 44 °C. All sweated.", ["It was above 44 °C.", "All sweated."]),
        ("Eiffel built it.[1] It is high.[[2]](https://a.org/w#cite_note-2) It is old.[note 3]",
         ["Eiffel built it.[1]", "It is high.[[2]](https://a.org/w#cite_note-2)",
          "It is old.[note 3]"]),
        ("यह पहला वाक्य है। यह दूसरा वाक्य है।", ["यह पहला वाक्य है।", "यह दूसरा वाक्य है।"]),
        ("هل توقفت الرحلات؟ لا، لم تتوقف.", ["هل توقفت الرحلات؟", "لا، لم تتوقف."]),
        ("这是第一句。这是第二句。", ["这是第一句。", "这是第二句。"]),
        ("The minister met the leaders of both parties in Paris\nPutin met Xi in the capital",
         ["The minister met the leaders of both parties in Paris", "Putin met Xi in the capital"]),
        ("The agency has found no proof in the last three years\n\nThe minister is ill",
         ["The agency has found no proof in the last three years", "The minister is ill"]),
        ("These are the things that the agency did not do:\n1. Help\n2. Call",
         ["These are the things that the agency did not do:", "1.", "Help", "2.", "Call"]),
        # one sentence each
        ("\"It works!\" the minister said on Friday.", None),
        ("Ships, trains etc. and all buses stopped.", None),
        ("The U.S. Senate met at 5 p.m. on Friday.", None),
        ("Dr. Smith and Mrs. Jones met Sen. Lee in St. Louis on Jan. 5.", None),
        ("Er kam am 5. Mai und am 31. Dezember nach Berlin.", None),
        ("Han kom den 5. mai til Oslo.", None),
        ("The agency said on Friday that it found no proof that\nthe drug works.", None),
        ("It cost 3.5 million and approx. five years.", None),
        ("He denied that the firm had paid Rs. 500 crore and that Sens. Lee and Fox knew.", None),
        ("The court did not say that Art. 5 or Rev. Jones was wrong, see p. 7 and fig. 3.", None),
        ("The network denied that Jeopardy! host Ken Jennings had been fired.", None),
        ("The theory that it was faked in a studio... is simply false.", None),
        ("The agency said on Friday that it has found no proof that\nPfizer knew of it.", None),
        ("There is no evidence that\nthe vaccine works.", None),
        ("They found no link\nbetween the two.", None),
        ("The claim about the soldiers who served there in\nAfghanistan is false.", None),
        ("The minister said that the state did not pay the\n500 million euros to them.", None),
        ("The claim that he has not paid any tax in the state is\nFake, the paper said.", None),
        ("El ministro negó que EE. UU. haya pagado a la Sra. López.", None),
        ("Die Bank bestritt, dass 500 Mio. Euro an Hr. Müller gezahlt wurden.", None),
        ("Es gibt keine Hinweise, dass die 3. Impfung unter Karl III. Fehler hatte.", None),
        ("Ministar je zanijekao da je 2023. godine tvrtka platila novac.", None),
        ("Суд не признал его виновным по ст. 159 УК РФ о мошенничестве.", None),
        ("Die Behörde hat nach eigenen Angaben keinen Hinweis darauf, dass der\nImpfstoff wirkt.",
         None),
    ],
)  # fmt: skip
def test_sentences(text, sentences):
    assert split(text) == (sentences or [text])


def test_a_hostile_page_takes_no_time():
    start = time.perf_counter()
    for piece in ("\n", ". ", "a.\n", ".", "5. ", "? a", ".[1]", "no:\n- a\n", "a that\nb ", " "):
        page = "The claims are false:\n" + piece * (200_000 // len(piece))
        doubted_lists(page, sentence_ends(page))
    assert time.perf_counter() - start < 4
