import time

import pytest

from app.quotes import find_quote
from app.words import same_word, without_accents

SAME = """
colour color, neighbouring neighboring, behavioural behavioral, favourites favorites
organise organize, organisers organizers, organisational organizational, analysed analyzed
recognisable recognizable, fertilisers fertilizers, realisation realization, advertise advertize
centre center, centres centers, centred centered, fibre fiber, theatre theater
defence defense, offences offenses, licences licenses, licenced licensed, pretence pretense
programme program, programmes programs, kilogramme kilogram, judgement judgment
acknowledgements acknowledgments, catalogue catalog, catalogued cataloged, dialogues dialogs
travelled traveled, cancelled canceled, fuelled fueled, dialled dialed, modelling modeling
counsellor counselor, councillors councilors, marvellous marvelous, jewellery jewelry
fulfil fulfill, fulfils fulfills, enrol enroll, enrolment enrollment, instalments installments
skilful skillful, wilfully willfully, practise practice, practising practicing
focussed focused, benefitted benefited, artefacts artifacts, aluminium aluminum
advisers advisors, manoeuvre maneuver, manoeuvres maneuvers, manoeuvred maneuvered
sulphate sulfate, whisky whiskey, storey story, storeys stories, amongst among
sizeable sizable, anaemia anemia, leukaemia leukemia, paediatric pediatric
archaeologists archeologists, foetus fetus, diarrhoea diarrhea, oestrogen estrogen
aesthetic esthetic, anaesthetic anesthetic, caesarean cesarean, coeliac celiac, apnoea apnea
homoeopathy homeopathy, mediaeval medieval, sceptical skeptical, scepticism skepticism
ageing aging, enquiry inquiry, enquiries inquiries, medallists medalists, panellist panelist
moulded molded, smouldering smoldering, ploughed plowed, cheque check, moustache mustache
tranquilliser tranquilizer, woollen woolen, speciality specialty, aeroplane airplane
yoghurt yogurt, discolouration discoloration, armoury armory, savouries savories
centrepiece centerpiece, theatregoers theatergoers, fibreglass fiberglass, meagre meager
worshipped worshiped, defenceless defenseless, learnt learned, whilst while
Erdoğan Erdogan, México Mexico, самолёт самолет, объёма объема, الإعلان الاعلان
claims claim, countries country, classes class, volcanoes volcano, increase increased
carry carried, visible visibly, recent recently, simple simply, programmes program
"""
DIFFERENT = """
Austria Australia, Niger Nigeria, Slovakia Slovenia, Guinea Guiana, county country
hypertension hypotension, interstate intrastate, personal personnel, marital martial
moral morale, honest honesty, human humane, careful careless, filled filed, needles needless
princes princess, Johnson Johnston, causal casual, adopted adapted, raised razed, prise prize
mourning morning, fourth forth, course corse, scoured scored, canoes canes
store story, timbre timber, belle belly, apple apply, multiple multiply
plane plan, striped strip, scraped scrap
found founded, wound wounded, killed killing, closed closing, closely closed, correctly corrected
stated stats, united units, raises raised, organisation organised
sixty sixties, million millions, thousand thousands
wurde würde, hatte hätte, konnte könnte, waren wären, zahlen zählen, fordern fördern
publie publié, aumento aumentó, aumentara aumentará, claim claim2, unit units
민주주의를 민족주의를, 전달되었습니다 중단되었습니다, 일천만명이 이천만명이, ペット用品 ベッド用品
ngoài ngoại, chiều chiếu, νόμος νομός, войны воины, pêcheur pécheur, hater hatred
"""


def pairs(text: str) -> list[list[str]]:
    return [pair.split() for line in text.strip().splitlines() for pair in line.split(", ")]


@pytest.mark.parametrize("a, b", pairs(SAME))
def test_the_same_word(a, b):
    assert same_word(a.lower(), b.lower()) and same_word(b.lower(), a.lower())
    source = f"The report from last week says that {a} was the main topic of the meeting."
    assert find_quote(f"says that {b} was the main topic of the meeting", source) == source


@pytest.mark.parametrize("a, b", pairs(DIFFERENT))
def test_words_that_only_look_alike(a, b):
    assert not same_word(a.lower(), b.lower()) and not same_word(b.lower(), a.lower())
    for x, y in ((a, b), (b, a)):
        source = f"The report from last week says that {x} was the main topic of the meeting."
        assert find_quote(f"says that {y} was the main topic of the meeting", source) is None


@pytest.mark.parametrize(
    "source, changes",
    [
        ("Labour won 411 seats in the general election held in July 2024.", "Labour Labor"),
        ("Organisers said the march ended before noon.", "Organisers Organizers"),
        ("Two people were hurt after a crash in the city centre.", "centre center"),
        (
            "The minister said the defence programme was approved last week.",
            "defence defense, programme program",
        ),
        (
            "Several organised labour groups called for a strike.",
            "organised organized, labour labor",
        ),
    ],
)
def test_another_spelling_at_either_end_and_side_by_side(source, changes):
    quote = source
    for british, american in pairs(changes):
        quote = quote.replace(british, american)
    assert quote != source and find_quote(quote, source) == source


@pytest.mark.parametrize(
    "source, quote",
    [
        (
            "Austria won three medals at the games in the spring.",
            "Australia won three medals at the games in the spring.",
        ),
        (
            "The team lost all of its games against Austria.",
            "The team lost all of its games against Australia.",
        ),
        (
            "The court did not approve the defence programme.",
            "The court did approve the defense program.",
        ),
        (
            "The Austrian labour minister spoke to the press on Friday.",
            "The Australian labor minister spoke to the press on Friday.",
        ),
    ],
)
def test_another_word_at_either_end_or_side_by_side_is_refused(source, quote):
    assert find_quote(quote, source) is None


@pytest.mark.parametrize(
    "source, quote",
    [
        ("Prime Minister Viktor Orbán said that he would block the plan.", "Viktor Orban said"),
        ("Venezuelan leader Nicolás Maduro rejected the offer on Friday.", "Nicolas Maduro"),
        ("The factory in Türkiye produced fewer cars than last year.", "Turkiye"),
        ("The bank will move its head office from Geneva to Zürich.", "Zurich"),
        ("The French striker Kylian Mbappé scored twice in the final.", "Mbappe"),
        ("The mayor of the city, Ekrem İmamoğlu, was held on Wednesday.", "Imamoglu"),
        ("The Portuguese leader José Sócrates denied all of the charges.", "Jose Socrates"),
    ],
)
def test_names_may_lose_their_accents(source, quote):
    plain = without_accents(source)
    assert quote in plain and plain != source
    assert find_quote(plain, source) == source


@pytest.mark.parametrize(
    "source, quote",
    [
        (
            "Er sagte: „Würde die Steuer im nächsten Jahr gesenkt, stiege der Konsum.“",
            "Wurde die Steuer im nächsten Jahr gesenkt, stiege der Konsum.",
        ),
        (
            "Es geht um die Würde des Menschen. Die Regierung würde das Gesetz im Mai ablehnen.",
            "Die Regierung wurde das Gesetz im Mai ablehnen.",
        ),
        (
            "DIE REGIERUNG WÜRDE DAS GESETZ IM MAI ABLEHNEN.",
            "Die Regierung wurde das Gesetz im Mai ablehnen.",
        ),
    ],
)
def test_a_capital_does_not_make_a_german_verb_a_name(source, quote):
    assert find_quote(quote, source) is None


def test_very_long_words_take_no_time():
    word = "a" * 500_000
    source = f"The report from last week says that {word} was the main topic of the meeting."
    start = time.monotonic()
    assert find_quote(source.replace(word, "b" * 400), source) is None
    assert time.monotonic() - start < 1
