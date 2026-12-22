"""Are two words the same word, only spelled or inflected differently? quotes.py asks this about a
quote that a model copied with a small slip. When in doubt the answer is no: a refused quote is
lost, but an accepted one with another meaning would be wrong."""

import re
import unicodedata

MIN_LETTERS = 5  # shorter words that look alike are too often different words
MAX_LETTERS = 40  # the time some patterns take grows with the square of the length

# British spelling -> American spelling. The result need not be a word: it is only compared.
SPELLINGS = tuple(
    (re.compile(british), american)
    for british, american in (
        # single words
        ("^adviser", "advisor"), ("^aeroplane", "airplane"), ("^age(?=i(ng|sm)$)", "ag"),
        ("^aluminium$", "aluminum"), ("^amongst$", "among"), ("^annexe$", "annex"),
        ("^artefact", "artifact"), ("^cheque(?=s?$)", "check"), ("^doughnut", "donut"),
        ("^enquir(?=[eiy])", "inquir"), ("^jewellery$", "jewelry"),
        ("^manoeuvre(?=s?$)", "maneuver"), ("^manoeuvr(?=[aei])", "maneuver"),
        ("^meagre$", "meager"), ("^(s?m)oul(?=[dt])", r"\1ol"), ("^moustache", "mustache"),
        ("^omelette", "omelet"), ("^plough", "plow"), ("^practis(?=e|ing)", "practic"),
        ("^sceptic", "skeptic"), ("^specialit(?=y$|ies$)", "specialt"), ("^storey$", "story"),
        ("^storeys$", "stories"), ("^sulph", "sulf"), ("^tranquilli", "tranquili"),
        ("^whilst$", "while"), ("^whisky$", "whiskey"), ("^woollen", "woolen"),
        ("^yoghurt", "yogurt"), ("^(burn|dream|learn|spoil)t$", r"\1ed"),
        ("^(benefit|bias|focus|target|worship)[pst](?=(e[ds]|ing|ers?)$)", r"\1"),
        # colour, neighbourhood, behavioural; not four, course or mourning
        ("^(.*[aeiouy][^aeiouy]+i?)our(?=(s|ed|ings?|ers?|abl[ey]|ites?|itism|hoods?|ful|fully"
         "|less|some|al|ally|ists?|ly|y|ies|ations?)?$)", r"\1or"),
        # organise, analysed, realisation; not prise (prize)
        ("^(.*[aeiouy].*[iy])s(?=(e[drs]?|ers|ing|abl[ey]|ation(s|al|ally)?)$)", r"\1z"),
        # centre, fibres, centred, theatregoer; not timbre or hatred
        ("(?<!tim)([bt])re(?=s?$)", r"\1er"), ("(?<!^ha)tred$", "tered"),
        ("^(cent|fib|theat)re(?=[fglp])", r"\1er"),
        ("enc(?=(e[ds]?|ing|eless)$)", "ens"),  # defence, licences
        ("ogue(?=s?$)", "og"), ("ogu(?=(ed|ing)$)", "og"),  # catalogue
        ("mme(?=s?$)", "m"), ("dgement", "dgment"), ("eabl(?=[ey]$)", "abl"),
        # travelled, counsellor, marvellous, medallist; not filled (filed)
        ("^(.*[aeiou].*([aeo]|ci))ll(?=(ed|ing|ers?|ors?|ists?|ous|ously)$)", r"\1l"),
        ("^(appal|distil|enrol|enthral|fulfil|instil)l(?=s?$)", r"\1"), ("ll(?=ment|ful)", "l"),
        # anaemia, archaeology, caesarean, diarrhoea
        ("(?<=[a-z])ae(?=[cdmo])", "e"), ("^ae(?=sth|tio)", "e"), ("^anaesth", "anesth"),
        ("^caes(?=ar[ei]an|ium)", "ces"), ("^mediaev", "mediev"), ("^(apn|c|f|hom)oe(?=[ailot])",
         r"\1e"), ("^oe(?=d|s)", "e"), ("rrhoea", "rrhea"),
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
    if max(len(x), len(y)) > MAX_LETTERS:
        return False
    plain = _plain(x), _plain(y)
    if x == plain[0] or y == plain[1]:  # one lacks the accents; with other accents it is another
        x, y = plain
    x, y = _american(x), _american(y)
    return x == y or _is_form_of(y, x) or _is_form_of(x, y)


def without_accents(word: str) -> str:
    """Erdoğan -> Erdogan. Only in scripts where a mark is an accent: in Korean, Japanese or Hindi
    it makes another letter, as it does in the Russian й."""
    letters = unicodedata.normalize("NFC", word)
    return "".join(_bare(c) for c in letters if not (c < _ACCENTS_END and unicodedata.combining(c)))


_ACCENTS_END = "\u0700"  # Latin, Greek, Cyrillic, Hebrew and Arabic come before it


def _bare(letter: str) -> str:
    base = unicodedata.normalize("NFD", letter)[0]
    return base if base < _ACCENTS_END and letter not in "йЙ" else letter


def _plain(word: str) -> str:
    """Without the accents that a model may drop. Those that can change the meaning stay: German
    umlauts (würde, wurde) and one on the last vowel (publié, publie)."""
    word = unicodedata.normalize("NFC", word)
    bases = [_bare(c) for c in word]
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
