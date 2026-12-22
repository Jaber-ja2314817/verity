import pytest

from app.quotes import find_quote
from app.words import same_word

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
aesthetic esthetic, Erdoğan Erdogan, México Mexico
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
