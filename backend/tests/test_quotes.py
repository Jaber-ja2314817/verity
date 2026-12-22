import time

import pytest

from app.quotes import find_quote, normalize, verify_quote

SOURCE = (
    "The Great Wall is not visible from low Earth orbit with the naked eye, "
    "according to NASA astronauts. It is very long but quite narrow."
)


def test_exact_match():
    assert verify_quote(
        "The Great Wall is not visible from low Earth orbit with the naked eye", SOURCE
    )


@pytest.mark.parametrize(
    "quote",
    [
        "the great wall is NOT visible from low earth orbit",  # case
        "The  Great   Wall is not\nvisible from low Earth orbit",  # extra spaces
        "according to NASA astronauts. It is very long",  # punctuation kept
        "according to NASA astronauts It is very long",  # punctuation dropped
        "Great Wall is not visible from low Earth orbit!!",  # extra punctuation
    ],
)
def test_normalized_differences_pass(quote):
    assert verify_quote(quote, SOURCE)


def test_curly_quotes():
    source = "The minister said it’s “clearly the largest project in the country’s history”."
    quote = "it's \"clearly the largest project in the country's history\""
    assert verify_quote(quote, source)


def test_paraphrase_fails():
    assert not verify_quote("Astronauts say the Great Wall cannot be seen from orbit", SOURCE)


def test_under_six_words_fails():
    assert not verify_quote("The Great Wall is", SOURCE)
    assert not verify_quote("", SOURCE)


def test_normalize():
    assert normalize("  Hello,   “World”! ") == "hello world"


# ---- verify_quote and "[...]" gaps


def test_quote_across_gap_fails():
    source = "The wall is long and thin.\n[...]\nIt is not visible from orbit at all."
    assert not verify_quote("The wall is long and thin. It is not visible", source)
    assert verify_quote("It is not visible from orbit at all", source)


# ---- find_quote: recovery of near-miss quotes

PAGE = (
    "The Eiffel Tower is 330 metres (1,083 ft) tall, about the same height as an 81-storey "
    "building. It was completed in 1889 for the World's Fair. Sales fell by 20% in 2023, the "
    "company said. The wall isn't visible from the Moon. Some people believe the wall can be "
    "seen from orbit. In fact it can't be seen with the naked eye from low Earth orbit."
    "\n[...]\n"
    "For the record: no manmade structures on Earth can be seen with the"
    "\n[...]\n"
    "be seen with the unaided eye from the Moon, astronauts say."
)


@pytest.mark.parametrize(
    "quote, expected",
    [
        # exact words: the source's own text and punctuation come back, grown to the sentence
        ("It was completed in 1889 for the World's Fair",
         "It was completed in 1889 for the World's Fair."),
        ("sales fell by 20% in 2023", "Sales fell by 20% in 2023, the company said."),
        # number format
        ("The Eiffel Tower is 330 metres (1083 ft) tall",
         "The Eiffel Tower is 330 metres (1,083 ft) tall, about the same height as an "
         "81-storey building."),
        # "percent" for "%", a dropped "'s", a contraction spelled out, US spelling
        ("Sales fell by 20 percent in 2023, the company said.",
         "Sales fell by 20% in 2023, the company said."),
        ("It was completed in 1889 for the World Fair.",
         "It was completed in 1889 for the World's Fair."),
        ("The wall is not visible from the Moon.", "The wall isn't visible from the Moon."),
        ("The Eiffel Tower is 330 meters (1,083 ft) tall",
         "The Eiffel Tower is 330 metres (1,083 ft) tall, about the same height as an "
         "81-storey building."),
        # an added article
        ("In fact it can't be seen with the naked eye from the low Earth orbit.",
         "In fact it can't be seen with the naked eye from low Earth orbit."),
        # a quote with "..." keeps its longest real piece
        ("Some people believe ... in fact it can't be seen with the naked eye from low Earth orbit",
         "In fact it can't be seen with the naked eye from low Earth orbit."),
        # glued across a "[...]" gap: the piece that keeps the negation, within one passage
        ("No manmade structures on Earth can be seen with the unaided eye from the Moon",
         "For the record: no manmade structures on Earth can be seen with the"),
        # a short table row is fine when it has a number and matches exactly
        ("completed in 1889 for", "It was completed in 1889 for the World's Fair."),
    ],
)  # fmt: skip
def test_find_quote_recovers_source_text(quote, expected):
    found = find_quote(quote, PAGE)
    assert found == expected
    assert verify_quote(found, PAGE)


@pytest.mark.parametrize(
    "quote",
    [
        "The Eiffel Tower is 300 metres (1,083 ft) tall",  # changed number
        "It was completed in 1899 for the World's Fair.",  # changed year
        "Sales fell by 2% in 2023, the company said.",
        "Sales rose by 20% in 2023, the company said.",  # changed verb
        "The wall is visible from the Moon.",  # negation dropped
        "In fact it can be seen with the naked eye from low Earth orbit.",
        "Some people believe the wall cannot be seen from orbit.",  # negation added
        "The Eiffel Tower is 330 metres tall, about the same height as an 81-storey building.",
        "In fact it can't be seen with the naked eye from high Earth orbit.",  # content word
        "Astronauts say the Great Wall cannot be seen from orbit",  # paraphrase
        "It was completed in 1889 for the Olympic Games.",
        "fell by 20%",  # too short
        "",
    ],
)
def test_find_quote_rejects_meaning_changes(quote):
    assert find_quote(quote, PAGE) is None


def test_find_quote_never_runs_across_a_gap():
    found = find_quote("can be seen with the be seen with the unaided eye", PAGE)
    assert found == "be seen with the unaided eye from the Moon, astronauts say."
    assert "[...]" not in (find_quote("no manmade structures on Earth can be seen", PAGE) or "")


def test_find_quote_spelling_variant_but_not_antonym():
    source = "The new policy was careful and its colour scheme is bright and cheerful today."
    assert find_quote("The new policy was careful and its color scheme is bright", source)
    assert find_quote("The new policy was careless and its colour scheme is bright", source) is None


def test_a_long_exact_copy_is_accepted():
    passage = " ".join(f"word{chr(97 + i % 26)}{chr(97 + i // 26)}" for i in range(300))
    assert find_quote(passage, f"Before. {passage}. After.") == f"{passage}."


@pytest.mark.parametrize(
    "source, quote",
    [
        # the first word stands in place of a "no"
        ("No deal was reached between the two sides on Friday night.",
         "The deal was reached between the two sides on Friday night."),
        ("According to the study, no link was found between the vaccine and autism.",
         "A link was found between the vaccine and autism."),
        ("Few patients in the study had serious side effects at the end.",
         "The patients in the study had serious side effects at the end."),
        # and it may be left out altogether
        ("Not all the passengers were rescued after the ferry sank.",
         "All the passengers were rescued after the ferry sank."),
        ("The drug isn't safe for children under the age of five.",
         "safe for children under the age of five"),
        ("A few countries support the proposal of the European Commission.",
         "Few countries support the proposal of the European Commission."),
        # numbers, signs and units
        ("About 40% of the patients died during the study, the doctors said.",
         "About 40 patients died during the study, the doctors said."),
        ("The bridge was built in the 1980s by a firm from Leeds.",
         "The bridge was built in 1980 by a firm from Leeds."),
        ("Unemployment rose to 5% in March, the highest in a decade.",
         "Unemployment rose 5% in March, the highest in a decade."),
        ("The company reported a loss of £2.5 billion for the last year.",
         "The company reported a loss of $2.5 billion for the last year."),
        ("Growth was -0.4% in the second quarter of the year.",
         "Growth was 0.4% in the second quarter of the year."),
        ("Between 3-5 people were hurt in the crash on the bridge.",
         "Between 35 people were hurt in the crash on the bridge."),
        # small words
        ("The study found that few patients had serious side effects.",
         "The study found that a few patients had serious side effects."),
        ("There is little evidence that the drug works in children.",
         "There is a little evidence that the drug works in children."),
        ("Israel was attacked by Iran in the night from Saturday to Sunday.",
         "Israel attacked Iran in the night from Saturday to Sunday."),
        ("Two police officers were shot in the city of Dallas on Thursday.",
         "Two police officers shot in the city of Dallas on Thursday."),
        ("The report found the claim not able to stand on its own.",
         "The report found the claim notable to stand on its own."),
        # English small words mean something else in other languages
        ("Le maire a dépensé trois cent mille euros pour la nouvelle école.",
         "Le maire a dépensé trois mille euros pour la nouvelle école."),
        ("Depremde on bin kişi hayatını kaybetti, yetkililer dün açıkladı.",
         "Depremde bin kişi hayatını kaybetti, yetkililer dün açıkladı."),
        ("Over to hundre mennesker ble drept i angrepet i går kveld.",
         "Over hundre mennesker ble drept i angrepet i går kveld."),
    ],
)  # fmt: skip
def test_small_words_and_signs_that_matter(source, quote):
    assert find_quote(quote, source) is None
    assert find_quote(source, source) == source


@pytest.mark.parametrize(
    "source, quote",
    [
        ("Prices rose by 5% in May, the office said.",
         "Prices rose by 5 per cent in May, the office said."),
        ("The firm paid $5 million to the city for the land.",
         "The firm paid 5 million to the city for the land."),
        ("Growth was −0.4% in the second quarter of the year.",
         "Growth was minus 0.4 percent in the second quarter of the year."),
        ("The army has 1 200 000 soldiers and the most tanks.",
         "The army has 1,200,000 soldiers and the most tanks."),
        ("The mountain is 8,848.86 metres high and the tallest in Asia.",
         "The mountain is 8 848.86 metres high and the tallest in Asia."),
        ("The café opened in 1889 and was the first in the city.",
         "The cafe opened 1889 and was the first in the city."),
        ("The president cannot stand for the office a third time.",
         "The president can't stand for the office a third time."),
        ("Le budget est de 1 200 euros par personne et par an.",
         "Le budget est de 1200 euros par personne et par an."),
        ("The talks between the two sides also covered trade.",
         "Talks between the two sides covered trade."),
    ],
)  # fmt: skip
def test_the_same_in_another_notation(source, quote):
    assert find_quote(quote, source) == source


def test_the_whole_sentence_is_shown_also_with_short_forms_in_it():
    source = (
        "It was a Friday. There is no evidence, the U.S. Centers for Disease Control said, that "
        "the vaccine causes autism in children. Dr. Jones agreed."
    )
    found = find_quote("the vaccine causes autism in children", source)
    assert found == source.removeprefix("It was a Friday. ").removesuffix(" Dr. Jones agreed.")
    german = "Der Minister bestritt am 5. Mai, dass die Firma das Geld an die Partei gezahlt hat."
    assert find_quote("die Firma das Geld an die Partei gezahlt hat", german) == german
    wrapped = "The agency says it has found no proof that\nthe vaccine causes autism in children."
    assert find_quote("the vaccine causes autism in children", wrapped).startswith("The agency")


def test_a_very_long_sentence_does_not_lose_its_negation():
    start = "evidence that the drug causes cancer in humans was found,"
    rest = " the agency said after" + " a long review of many papers" * 20 + "."
    assert find_quote(start, f"No good {start}{rest}") is None
    assert find_quote(start, f"Some {start}{rest}") == f"Some {start}"


def test_of_two_similar_sentences_the_closer_one_is_shown():
    british = "Labour won the election with a large majority in the lower house, the BBC said."
    australian = "Labor won the election with a large majority in the lower house."
    quote = "Labor won the election with large majority in the lower house."
    assert find_quote(quote, f"{british} {australian}") == australian
    assert find_quote(quote, f"{australian} {british}") == australian


@pytest.mark.parametrize("source", ["", "...", "| --- |", "[...]", "—", "\n\n"])
def test_a_source_without_words_has_no_quote(source):
    assert find_quote("The company said that profits rose last year", source) is None


def test_a_very_long_word_takes_no_time():
    source = f"The report from last week says that {'a' * 500_000} was the main topic of it."
    start = time.perf_counter()
    assert find_quote(source.replace("a" * 500_000, "b" * 400), source) is None
    assert time.perf_counter() - start < 1


@pytest.mark.parametrize(
    "quote",
    ["the cat sat on a mat and " * 600, "a b " * 3000, "a b a b a b a b a c... " * 1500,
     "the cat sat on a mat and " * 28, "a b " * 98 + "c d",
     "... ".join(["the cat sat on a mat and " * 28] * 5)],
)  # fmt: skip
def test_a_model_that_repeats_itself_does_not_block_the_server(quote):
    """These took up to 50 seconds."""
    start = time.perf_counter()
    for page in (("the cat sat on the mat and " * 100)[:2500], ("a b a a b " * 500)[:2500]):
        find_quote(quote, page)
    assert time.perf_counter() - start < 2
