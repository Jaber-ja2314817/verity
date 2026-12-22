import pytest

from app.quotes import find_quote
from app.words import is_english, lacks_accents, same_word, without_accents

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
claim claim2, unit units, hater hatred
"""
# In other languages: the word of the page, then what a model wrote.
DROPPED_ACCENTS = """
Erdoğan Erdogan, préféré préferé, références réferences, inflação inflacao, самолёт самолет
объёма объема, الإعلان الاعلان, Kılıçdaroğlu Kılıçdaroglu, Świątek Swiątek
أن ان, إلى الى, الأمم الامم
"""
OTHER_WORDS = """
würde wurde, wurde würde, hätte hatte, könnte konnte, wären waren, zählen zahlen, fördern fordern
Förderung Forderung, Lösung Losung, Zählung Zahlung, spåra spara, mördades mördade, dræbtes dræbte
publié publie, publie publié, aumentó aumento, aumentará aumentara, pêcheur pécheur, zadania żądania
민주주의를 민족주의를, 전달되었습니다 중단되었습니다, 일천만명이 이천만명이, ペット用品 ベッド用品
ngoài ngoại, chiều chiếu, νόμος νομός, войны воины, voter votre, monter montre, bereit bereits
مئة مية, لا لأ, là la, está esta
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


@pytest.mark.parametrize("page, copy", pairs(DROPPED_ACCENTS))
def test_dropped_accents_on_a_page_in_another_language(page, copy):
    assert lacks_accents(copy.lower(), page.lower())
    source = f"Le rapport publié hier parle surtout de {page} et de ses effets sur la ville."
    assert find_quote(f"Le rapport publié hier parle surtout de {copy} et de ses", source) == source


@pytest.mark.parametrize("page, copy", pairs(OTHER_WORDS))
def test_other_words_on_a_page_in_another_language(page, copy):
    source = f"Le rapport publié hier parle surtout de {page} et de ses effets sur la ville."
    assert find_quote(f"Le rapport publié hier parle surtout de {copy} et de ses", source) is None


def test_which_pages_are_english():
    english = "Unemployment rose to 5% in March and was the highest in a decade."
    others = [
        "Le chômage a augmenté de 5 % en mars, selon un article cité par The Guardian et repris "
        "ensuite par plusieurs journaux français et belges au cours de la semaine dernière.",
        "Die Zahl der Arbeitslosen ist im März gestiegen, wie das Amt am Montag mitteilte.",
        "Het aantal werklozen is in maart gestegen, of dat blijvend is, is niet bekend.",
    ]
    assert is_english(english)
    table = "".join(f"\n| China | {year} | 1,397,715,000 | 18.1% |" for year in range(1990, 2020))
    assert is_english(f"In 2019 the population of France was 67,059,887.{table}")
    assert not any(is_english(text) for text in others)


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
            "Several organised labour groups called for the strike.",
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
    "source",
    [
        "Prime Minister Viktor Orbán said that he would block the plan.",
        "Orbán said on Friday that he would block the plan.",
        "In Budapest, Orbán told reporters that the talks had failed. Tags: Orban",
        "Venezuelan leader Nicolás Maduro rejected the offer on Friday.",
        "The bank will move its head office from Türkiye to Zürich.",
        "The mayor of the city, Ekrem İmamoğlu, was held on Wednesday.",
        "The Portuguese leader José Sócrates denied all of the charges.",
        "The philosopher Søren Kierkegaard was born in the city in 1813.",
        "Pope John Paul II was born Karol Wojtyła in the town of Wadowice.",
        "Opposition leader Kemal Kılıçdaroğlu won 47.8% of the vote.",
    ],
)
def test_names_on_an_english_page_may_lose_their_accents(source):
    plain = " ".join(without_accents(w) for w in source.removesuffix(" Tags: Orban").split())
    assert plain.isascii() and plain not in source
    assert find_quote(plain, source) == source.removesuffix(" Tags: Orban")
