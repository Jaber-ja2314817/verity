"""Are two words the same word, only written differently? quotes.py asks this about a quote that a
model copied with a small slip. When in doubt the answer is no: a refused quote is lost, but an
accepted one with another meaning would be wrong."""

import re
import unicodedata

ALEF = "\u0627"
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


NEGATIONS = frozenset("not no never nor neither none nobody nothing nowhere cannot without".split())
# Words that say that a claim is not true.
DENIALS = frozenset(
    "false falsely untrue denied denies deny denying rejected rejects reject refuted refutes hoax "
    "myth myths fake wrong incorrect unfounded baseless debunked misleading".split()
)
# Common words that no other widespread language has.
ENGLISH = frozenset("the and that with this from which were would their they about".split())
_LETTERS = str.maketrans({"ł": "l", "ø": "o", "đ": "d", "ı": "i", "ß": "ss", "æ": "ae", "œ": "oe"})


def is_english(text: str) -> bool:
    """English text has about one of these in eight words, other text hardly any. Names and
    numbers do not count, or a page with a large table would not be English."""
    words = re.findall(r"[^\W\d_]+", text)
    small = sum(not w[0].isupper() for w in words)
    return 25 * sum(w.lower() in ENGLISH for w in words) >= (small or len(words))


def same_word(x: str, y: str) -> bool:
    """For English words in lower case and without accents. Yes for colour and color, or claim and
    claims. No for words that merely look alike, such as Austria and Australia."""
    if not (x.isalpha() and y.isalpha()) or min(len(x), len(y)) < MIN_LETTERS:
        return False
    if max(len(x), len(y)) > MAX_LETTERS:
        return False
    x, y = _american(x), _american(y)
    return x == y or _is_form_of(y, x) or _is_form_of(x, y)


def without_accents(word: str) -> str:
    """Erdoğan -> Erdogan. On an English page an accent never makes another word."""
    if word.isascii():
        return word
    letters = unicodedata.normalize("NFC", word.translate(_LETTERS))
    bases = (unicodedata.normalize("NFD", c)[0] for c in letters)
    return "".join(b if b.isascii() else c for b, c in zip(bases, letters, strict=True))


def lacks_accents(copy: str, original: str) -> bool:
    """For pages in other languages: is `copy` the same word with some accents dropped? Not one
    that can change the meaning: ä, ö, ü and å (würde, wurde), the accent on the last vowel
    (publié, publie), and marks that make another letter, as in Russian й, Korean or Hindi. In a
    short word only the hamza on an Arabic alef may be missing."""
    if len(copy) != len(original):
        return False
    short = len(copy) < MIN_LETTERS
    bases = [unicodedata.normalize("NFD", c)[0] for c in original]
    last_vowel = max((i for i, b in enumerate(bases) if b in "aeiouy"), default=-1)
    return all(
        a == c
        or (a == b and b < "\u0700" and c not in "äöüåй" and i != last_vowel)
        and (b == ALEF or not short)
        for i, (a, b, c) in enumerate(zip(copy, bases, original, strict=True))
    )  # Latin, Greek, Cyrillic and Arabic letters come before U+0700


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
