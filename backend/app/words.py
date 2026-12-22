"""Are two words the same word, only spelled or inflected differently? quotes.py asks this about a
quote that a model copied with a small slip. When in doubt the answer is no: a refused quote is
lost, but an accepted one with another meaning would be wrong."""

import re
import unicodedata

MIN_LETTERS = 5  # shorter words that look alike are too often different words

# British spelling -> American spelling. The result need not be a word: it is only compared.
SPELLINGS = tuple(
    (re.compile(british), american)
    for british, american in (
        ("^adviser", "advisor"), ("^aluminium$", "aluminum"), ("^amongst$", "among"),
        ("^artefact", "artifact"), ("^benefitt(?=ed|ing)", "benefit"),
        ("^focuss(?=e|ing)", "focus"), ("^jewellery$", "jewelry"),
        ("^manoeuvre(?=s?$)", "maneuver"), ("^manoeuvr(?=ed|ing)", "maneuver"),
        ("^practis(?=e|ing)", "practic"), ("^storey$", "story"), ("^storeys$", "stories"),
        ("^sulph", "sulf"), ("^whisky$", "whiskey"),
        # colour, neighbourhood, behavioural; not four, course or mourning
        ("^(.*[aeiouy][^aeiouy]+i?)our(?=(s|ed|ing|ers?|abl[ey]|ites?|itism|hoods?|ful|fully"
         "|less|al|ally|ists?|ly|y)?$)", r"\1or"),
        # organise, analysed, realisation; not prise (prize)
        ("^(.*[aeiouy].*[iy])s(?=(e[drs]?|ers|ing|abl[ey]|ation(s|al|ally)?)$)", r"\1z"),
        ("(?<!tim)([bt])re(?=s?$)", r"\1er"), ("tred$", "tered"),  # centre, fibres, centred
        ("enc(?=(e[ds]?|ing)$)", "ens"),  # defence, licences
        ("ogue(?=s?$)", "og"), ("ogu(?=(ed|ing)$)", "og"),  # catalogue
        ("mme(?=s?$)", "m"), ("dgement", "dgment"), ("eable$", "able"),
        # travelled, counsellor, marvellous; not filled (filed)
        ("^(.*[aeiou].*([aeo]|ci))ll(?=(ed|ing|ers?|ors?|ous|ously)$)", r"\1l"),
        ("^(appal|distil|enrol|fulfil|instil)l(?=s?$)", r"\1"), ("ll(?=ment|ful)", "l"),
        ("(?<=[a-z])ae(?=[cdmo])", "e"), ("^ae(?=sth)", "e"),  # anaemia, archaeology
        ("^foet", "fet"), ("^oe(?=d|s)", "e"), ("rrhoea", "rrhea"),
    )
)  # fmt: skip
NUMBERS = frozenset(
    "hundred thousand million billion trillion dozen "
    "twenty thirty forty fifty sixty seventy eighty ninety".split()
)  # sixty is not the sixties, and a million is not millions
NOT_PAST = frozenset("bound found ground wound".split())  # founded is not the past of found
_LE = re.compile("([aiou]|um)ble$|(bt|mp|ng|nt)le$")  # visible, visibly; not apple, apply
_DOUBLES = re.compile("^[^aeiou]+[aeiou][^aeiouwxy]$")  # strip, stripped; striped is of stripe


def same_word(x: str, y: str) -> bool:
    """Both in lower case. Yes for colour and color, or claim and claims. No for words that merely
    look alike, such as Austria and Australia or hypertension and hypotension."""
    if not (x.isalpha() and y.isalpha()) or min(len(x), len(y)) < MIN_LETTERS:
        return False
    x, y = _american(_plain(x)), _american(_plain(y))
    return x == y or _is_form_of(y, x) or _is_form_of(x, y)


def _plain(word: str) -> str:
    """Without the accents that models drop from names (Erdoğan). Those that can change the
    meaning stay: German umlauts (würde, wurde) and one on the last vowel (publié, publie)."""
    word = unicodedata.normalize("NFC", word)
    bases = [unicodedata.normalize("NFD", c)[0] for c in word]
    last_vowel = max((i for i, c in enumerate(bases) if c in "aeiouy"), default=-1)
    return "".join(
        c if c in "äöü" or i == last_vowel else base
        for i, (c, base) in enumerate(zip(word, bases, strict=True))
    )


def _american(word: str) -> str:
    for british, american in SPELLINGS:
        word = british.sub(american, word)
    return word


def _is_form_of(form: str, base: str) -> bool:
    if base in NUMBERS:
        return False
    if form == base + "s":
        return base[-1] != "s"  # princes, princess
    if form == base + "es":
        return base.endswith(("s", "x", "z", "ch", "sh", "o"))
    if form == base + "ed" or (base[-1] == "e" and form == base + "d"):
        return base not in NOT_PAST and not _DOUBLES.search(base)
    if base[-1] == "y" and form in (base[:-1] + "ies", base[:-1] + "ied"):
        return True
    return form == base + "ly" or (_LE.search(base) is not None and form == base[:-1] + "y")
