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
        ("The vaccine was not as effective in people over the age of 80.",
         "The vaccine was not effective in people over the age of 80."),
        ("The virus is not just a flu, the doctors at the clinic say.",
         "The virus is not a flu, the doctors at the clinic say."),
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
        ("وأعلنت الوزارة أن عدد الإصابات بلغ ١٢٣٤ إصابة يوم الأحد.",
         "وأعلنت الوزارة أن عدد الإصابات بلغ 1235 إصابة يوم الأحد."),
        ("وبلغت الزيادة في عدد السكان ٢٫٥٪ في العام الماضي.",
         "وبلغت الزيادة في عدد السكان 25% في العام الماضي."),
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
        ("وبلغ عدد السكان ١٬٢٣٤٬٥٦٧ نسمة بزيادة ٢٫٥٪ في العام الماضي.",
         "وبلغ عدد السكان 1,234,567 نسمة بزيادة 2.5% في العام الماضي."),
        ("وأعلنت الوزارة أن عدد الإصابات بلغ ١٢٣٤ إصابة يوم الأحد.",
         "واعلنت الوزارة ان عدد الاصابات بلغ 1234 اصابة يوم الاحد"),
        ("Scientists say that CO₂ levels in the area of 31,722 km² are high.",
         "Scientists say that CO2 levels in the area of 31,722 km2 are high."),
        ("Scientists say that CO2 levels in the area of 31,722 km2 are high.",
         "Scientists say that CO₂ levels in the area of 31,722 km² are high."),
        ("India won the T20 World Cup in Barbados in the summer of 2024.",
         "India won T20 World Cup in Barbados in the summer of 2024."),
        ("Between 5% – 10% of the patients had a fever after the first dose.",
         "Between 5%–10% of the patients had a fever after the first dose."),
        ("At 20°–25° the plants in the garden grew twice as fast.",
         "At 20° – 25° the plants in the garden grew twice as fast."),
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


def test_a_line_break_does_not_hide_the_denial_before_it():
    denied = "The spokesman denied on Monday that the owner of the company had met"
    rest = "President Biden in the spring to talk about the new bridge and to pay for it."
    page = f"{denied}\n{rest}\n\nWhat happens next"
    assert find_quote("President Biden in the spring to talk about the bridge", page) is None
    assert find_quote(rest, page) == f"{denied} {rest}"
    late = "The firm says that it will not, in any of the ways that are listed in the law, " + (
        "sell the data of\nthe people who use the site or of their friends to other firms, " * 4
    )
    late += "or go on to\nask the State for any help."
    assert find_quote("ask the State for any help", late) is None


def test_a_very_long_sentence_does_not_lose_its_negation():
    start = "evidence that the drug causes cancer in humans was found,"
    rest = " the agency said after" + " a long review of the many papers" * 20 + "."
    assert find_quote(start, f"No good {start}{rest}") is None
    assert find_quote(start, f"The claim that {start}{rest[:-1]}, is false.") is None
    german = "Dass der Minister das Geld von der Firma bekommen hat,"
    more = " wie es in einem Brief an die Zeitung hieß," * 20 + " ist nicht wahr."
    assert find_quote(german, german + more) is None
    assert find_quote(german + more, german + more) == german + more
    assert find_quote(start, f"Some {start}{rest}") == f"Some {start}"


FALSE_CLAIMS = """The office for health looked at 5 videos. The following claims in them are false:

1. The vaccine contains a microchip that tracks people. It is as small as a grain.
2. The vaccine causes cancer in children under the age of twelve.

The office will look at more videos next week and publish the result."""


@pytest.mark.parametrize(
    "source, quote, shown",
    [
        (FALSE_CLAIMS, "The vaccine causes cancer in children under the age of twelve",
         "The office for health looked at 5 videos. The following claims in them are false: 1. The "
         "vaccine contains a microchip that tracks people. It is as small as a grain. 2. The "
         "vaccine causes cancer in children under the age of twelve."),
        (FALSE_CLAIMS, "The office will look at more videos next week",
         "The office will look at more videos next week and publish the result."),
        ("## Myths about the virus\n\n* Hot water with lemon kills the virus in the throat",
         "Hot water with lemon kills the virus in the throat",
         "Myths about the virus * Hot water with lemon kills the virus in the throat"),
        ("Claim:\nThe moon landing was filmed in a studio in Nevada. It was on Facebook.",
         "The moon landing was filmed in a studio in Nevada",
         "Claim: The moon landing was filmed in a studio in Nevada."),
        ("Diese Behauptungen sind falsch:\n- Die Impfung macht Kinder und Erwachsene krank",
         "Die Impfung macht Kinder und Erwachsene krank",
         "Diese Behauptungen sind falsch: - Die Impfung macht Kinder und Erwachsene krank"),
        ("You cannot get the virus from\n* a mosquito that has bitten a person who is ill",
         "a mosquito that has bitten a person who is ill",
         "You cannot get the virus from * a mosquito that has bitten a person who is ill"),
        ("(2) The licence does not extend to\n(a) the sale of beer to people under 18, or",
         "the sale of beer to people under 18",
         "(2) The licence does not extend to (a) the sale of beer to people under 18, or"),
        ("- These are false:\n  1. The virus is old\n     - A doctor said so\n"
         "  2. The virus was made by the US army\n- Wash your hands.",
         "The virus was made by the US army",
         "- These are false: 1. The virus is old - A doctor said so 2. The virus was made by the "
         "US army"),
        ("These claims are false:\n\n 9. The virus is old\n10. The virus was made by the US army",
         "The virus was made by the US army",
         "These claims are false: 9. The virus is old 10. The virus was made by the US army"),
        ("These claims are false:\n\n1.\tThe virus is old.\n\n\tA doctor said so.\n\n"
         "2.\tThe virus was made by the US army.", "The virus was made by the US army",
         "These claims are false: 1. The virus is old. A doctor said so. 2. The virus was made by "
         "the US army."),
        ("The office gives this advice:\n- Wash your hands often with soap and hot water",
         "Wash your hands often with soap and hot water",
         "Wash your hands often with soap and hot water"),
        ("## The minister did not resign\n\nThe minister said on Friday that the talks go on.",
         "The minister said on Friday that the talks go on",
         "The minister said on Friday that the talks go on."),
    ],
)  # fmt: skip
def test_an_item_of_a_list_is_shown_with_the_line_that_calls_it_false(source, quote, shown):
    assert find_quote(quote, source) == shown


ITEMS = "".join(f"\n- The vaccine number {i} makes all of the people ill" for i in range(40))


@pytest.mark.parametrize(
    "opening, shown_far_down",
    [
        ("These claims about the vaccines are false:", False),
        ("## Myths about the vaccines", False),
        ("The following is not true:", False),
        ("Scientists do not know whether:", False),
        ("The man goes on to claim that:", False),
        ("There is no 5G network in these places where people fell ill:", False),
        ("# 40 facts you probably didn't know about the vaccines", True),
        ("## Why this vaccine is not like the others", True),
        ("## How to claim for the harm done by a vaccine", True),
        ("Annex II to Regulation (EU) No 1169/2011 says this:", True),
        ("The agency has to act without undue delay in these cases:", True),
    ],
)
def test_an_item_far_down_a_list_of_false_claims_is_not_shown(opening, shown_far_down):
    source = opening + ITEMS
    assert find_quote("The vaccine number 3 makes all of the people ill", source) is not None
    far = find_quote("The vaccine number 30 makes all of the people ill", source)
    assert far == ("The vaccine number 30 makes all of the people ill" if shown_far_down else None)


def test_a_list_of_false_claims_inside_another_list():
    source = f"# Why you should not worry{ITEMS}\n- These are false:\n  - The army made the virus"
    assert find_quote("The army made the virus", source, min_words=5) is None


@pytest.mark.parametrize(
    "source",
    [
        # the list ends at the next numbered paragraph, at a line that is less indented, ...
        "1. The rule does not apply to:\n(a) books from the state library\n(b) papers\n2. {}",
        "    It did not sell these:\n\n    - the old mill\n    - the farm\n\n    {}",
        "1. You should not come if you have:\n   - a fever\n   - a cough\n2. {}",
        # ... and an item that ends in a comma does not open a new one
        "(3) An operator shall—\n(a) keep no other notice near it,\n(b) show the licence.\n(4) {}",
    ],
)
def test_the_text_after_a_list_does_not_belong_to_it(source):
    text = "The owner of the company pays a fine of 500 euros."
    assert find_quote(text, source.format(text)) in (text, f"(4) {text}")


HEADLINES = """Senate leaders say no deal on Ukraine aid before the new year
Fed holds interest rates steady and signals three cuts in 2024
Harvard president will not resign over antisemitism testimony
Israel says it does not want to govern Gaza after the war
FDA denies request to ban certain hair-straightening chemicals
Inflation steigt im Mai auf den höchsten Stand seit fast 50 Jahren
Volkswagen baut in Wolfsburg 4000 Stellen in der Verwaltung ab
Zahl der Arbeitslosen sinkt im November auf 2,6 Millionen Menschen"""


@pytest.mark.parametrize("lines", [HEADLINES, HEADLINES[-196:], HEADLINES * 3])
def test_each_line_of_a_list_of_headlines_is_a_quote_of_its_own(lines):
    for line in HEADLINES.splitlines()[-3:]:
        assert find_quote(line, lines) == line


@pytest.mark.parametrize(
    "source",
    [
        "Macron veut supprimer toutes les pensions des veuves en 2025 ?",
        "Le ministre a dit qu'il était « très content du résultat de la réunion »",
        "❌ Drink bleach once a day to kill the virus in your body.",
        "Drink bleach once a day to kill the virus in your body ❌",
        "< 5 % der Patienten hatten nach der ersten Dosis noch Fieber.",
    ],
)
def test_a_sign_with_a_space_before_or_after_it_is_shown(source):
    words = source.strip("❌<?» ").rstrip(".")
    assert find_quote(words, f"{source}\n\nMore text.") == source
    myth = "Garlic protects you from the new virus."
    assert find_quote(myth, f"❌ {myth} ✅ Garlic is healthy.") == f"❌ {myth}"
    row = "| Drink bleach once a day to kill the virus in your body | ❌ |"
    assert "❌" in find_quote("Drink bleach once a day to kill the virus in your body", row)


def test_a_sentence_ends_at_its_footnote_mark():
    first = "The tower was built in the year 1889 by the company of Eiffel.[1]"
    source = f"{first} {'It is not the tallest one of them.[2] ' * 12}"
    assert find_quote(first.removesuffix("[1]"), source) == first


def test_a_joined_quote_keeps_the_word_false():
    claim = "Vaccinated children get autism ten times as often as other children."
    verdict = "That claim is false, says the institute in Berlin."
    assert find_quote(f"{claim} {verdict}", f"{claim}\n[...]\n{verdict}") == verdict
    german = "Geimpfte Kinder erkranken zehnmal so oft an Autismus wie andere Kinder."
    verdict = "Das ist nicht wahr, sagt das Institut in Berlin."
    assert find_quote(f"{german} {verdict}", f"{german}\n[...]\n{verdict}") is None


def test_a_hindi_sentence_is_shown_with_its_not_at_the_end():
    source = (
        "सोशल मीडिया पर पिछले कुछ दिनों से एक वीडियो तेजी से वायरल हो रहा है "
        "जिसमें कहा जा रहा है कि कोरोना की वैक्सीन लगवाने से महिलाओं और पुरुषों "
        "में बांझपन की समस्या हो जाती है लेकिन स्वास्थ्य मंत्रालय के अनुसार "
        "इस बात का कोई वैज्ञानिक सबूत नहीं है।"
    )
    quote = "कोरोना की वैक्सीन लगवाने से महिलाओं और पुरुषों में बांझपन की समस्या हो जाती है"
    assert find_quote(quote, f"{source} यह दूसरा वाक्य है।") == source
    assert find_quote(quote.replace("जाती", "जाता"), source) is None
    source = "फ़िल्म अभिनेता ने कहा कि चाँद पर पहुँचने वाला भारत दुनिया का चौथा देश है।"
    quote = "फिल्म अभिनेता ने कहा कि चांद पर पहुंचने वाला भारत दुनिया का चौथा देश है।"
    assert find_quote(quote, source) == source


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
