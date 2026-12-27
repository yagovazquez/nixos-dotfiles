"""The nouns for the gender game, and why each one is der, die or das."""

import json
import re
import sqlite3
from collections import Counter, defaultdict
from dataclasses import dataclass

from . import dictionary
from .dictionary import ARTICLES, _frequency, short
from .paths import cache
from .store import key

COMMON = 3.7  # Zipf frequency: about the 2500 most used nouns
VERSION = 1  # of the remembered list
# Spelled like some other word, so they can't be told apart by frequency.
KEEP = set(
    "Zeit Weg Frau Abend Raum Rahmen Klasse Licht Kraft Schuld Ehe Plan Sonne Wagen Schaden Rücken Wert Fest Recht"
    " Leben Essen Unternehmen Mittel Dank Liebe Junge Morgen Arm Laden Rat Bitte Angst".split()
)
DROP = {"Des", "Soll", "Stieg", "Schrieb", "Lat", "Hunter", "Sperma"}
# Endings that decide the gender; how often, and the exceptions, are counted.
ENDINGS = {
    "f": "ung heit keit schaft ion tät ik enz anz ie ei age ade ur e".split(),
    "n": "chen lein ment tum um ma nis ett".split(),
    "m": "ismus ist ling or eur ig er".split(),
}


@dataclass(frozen=True)
class Noun:
    word: str
    gender: str  # m, f or n
    plural: str
    meaning: str

    @property
    def article(self):
        return ARTICLES[self.gender]

    @property
    def answer(self):
        return self.gender

    @property
    def title(self):
        return f"{self.article} {self.word}"


@dataclass
class Rule:
    ending: str
    gender: str
    share: float
    examples: list[Noun]
    exceptions: list[Noun]


def _meaning(glosses):
    parts = list(dict.fromkeys(short(re.sub(r"^\([^)]*\) ", "", g)) for g in glosses[:3]))
    text = ", ".join(parts[:2])
    return text if len(text) <= 50 else parts[0][:50]


def _read(db):
    """{word: [Noun]} with one per gender, and {word: kinds of other words spelled the same}."""
    nouns, others = defaultdict(list), defaultdict(set)
    for word, pos, gender, forms, glosses in db.execute("SELECT word, pos, gender, forms, glosses FROM entry ORDER BY id"):
        if pos == "noun":
            if gender in ARTICLES and re.fullmatch(r"[A-ZÄÖÜ][a-zäöüß]{2,}", word):
                if gender not in {n and n.gender for n in nouns[word]}:
                    nouns[word].append(Noun(word, gender, forms, _meaning(json.loads(glosses))))
            elif gender != "pl" and word[:1].isupper():
                nouns[word].append(None)  # "der/das Joghurt": nothing to learn
        else:
            others[word].add("name" if pos == "name" else "word")
    return nouns, others


def common(file=None):
    """The most used nouns with a single gender, most used first."""
    file = file or dictionary.path()
    remembered = cache() / "nouns.json"
    stamp = [VERSION, file.stat().st_mtime_ns]
    try:
        saved = json.loads(remembered.read_text())
        if saved["stamp"] == stamp:
            return [Noun(*row) for row in saved["nouns"]]
    except (OSError, ValueError, KeyError, TypeError):
        pass
    db = sqlite3.connect(f"file:{file}?mode=ro", uri=True)
    try:
        nouns, others = _read(db)
        kinds = defaultdict(set)  # what else a spelling is a form of
        for form, word, pos in db.execute("SELECT form, word, pos FROM form"):
            kinds[form].add(pos)
    finally:
        db.close()

    def good(word, noun):
        low = word.lower()
        if word in DROP:
            return False
        if word in KEEP:
            return True
        if low in others or word in others or "noun" in kinds[word] or "adj" in kinds[low]:
            return False  # Aber, Klaus, Tage, Gute
        return bool(noun.plural) or "verb" not in kinds[low]  # not "Habe", but "Frage"

    found = [
        (frequency, options[0]) for word, options in nouns.items()
        if len(options) == 1 and options[0] and good(word, options[0]) and (frequency := _frequency(word)) >= COMMON
    ]
    found.sort(key=lambda f: -f[0])
    result = [noun for _, noun in found]
    remembered.write_text(json.dumps({"stamp": stamp, "nouns": [list(vars(n).values()) for n in result]}, ensure_ascii=False))
    return result


def from_decks(cards, file=None):
    """Nouns among your Anki cards: [(word, definition or "")] -> [Noun]"""
    db = sqlite3.connect(f"file:{file or dictionary.path()}?mode=ro", uri=True)
    try:
        result = []
        for word, definition in cards:
            named = re.search(r"Noun: ([^|]+)", definition)
            if definition and not named:
                continue  # the card is about the verb or adjective
            word = word[:1].upper() + word[1:]
            options = {}
            for gender, forms, glosses in db.execute(
                "SELECT gender, forms, glosses FROM entry WHERE word = ? AND pos = 'noun' ORDER BY id", (word,)
            ):
                options.setdefault(gender, (forms, json.loads(glosses)))
            if named and len(options) > 1:  # der Kunde (customer), not die Kunde (tidings)
                wanted = set(re.findall(r"\w{3,}", named[1].lower()))
                options = {
                    g: o for g, o in options.items() if wanted & set(re.findall(r"\w{3,}", " ".join(o[1]).lower()))
                }
            if len(options) == 1 and (gender := next(iter(options))) in ARTICLES:
                forms, glosses = options[gender]
                result.append(Noun(word, gender, forms, named[1].strip()[:50] if named else _meaning(glosses)))
        return result
    finally:
        db.close()


class Reasons:
    """Explains genders with endings and compounds."""

    def __init__(self, nouns):
        self.nouns = {n.word: n for n in nouns}
        members = defaultdict(list)
        for noun in self.nouns.values():
            if ending := self._ending(noun.word):
                members[ending].append(noun)
        self.rules = {}
        for gender, endings in ENDINGS.items():
            for ending in endings:
                group = members[ending]
                share = Counter(n.gender for n in group)[gender] / len(group) if group else 0
                if len(group) >= 5 and share >= 0.75:
                    self.rules[ending] = Rule(
                        ending, gender, share, [n for n in group if n.gender == gender][:5],
                        [n for n in group if n.gender != gender][:6],
                    )

    @staticmethod
    def _ending(word):
        """The longest ending it has: Regisseur is -eur, not -ur."""
        found = [e for group in ENDINGS.values() for e in group if word.endswith(e) and len(word) >= len(e) + 2]
        return max(found, key=len, default=None)

    def _last_part(self, noun):
        """Haustür -> die Tür"""
        for cut in range(3, len(noun.word) - 2):
            tail = self.nouns.get(noun.word[cut:].capitalize())
            if tail and tail.gender == noun.gender:
                head = noun.word[:cut]
                for joint in ("", "s", "es", "n", "en"):
                    if head.endswith(joint) and head[: len(head) - len(joint)] in self.nouns:
                        return tail
        return None

    def why(self, noun):
        """One line that helps to remember it; nothing if no rule fits."""
        if tail := self._last_part(noun):
            return f"The last part decides: {tail.title}"
        if noun.gender == "f" and noun.word.endswith("in"):
            man = self.nouns.get(noun.word[:-2]) or self.nouns.get(noun.word[:-2] + "e")
            if man and man.gender == "m":
                return f"-in makes the female form of {man.title}"
        rule = self.rules.get(self._ending(noun.word))
        if not rule:
            return ""
        article = ARTICLES[rule.gender]
        if rule.gender == noun.gender:
            return f"-{rule.ending} is {'always' if rule.share == 1 else f'{rule.share:.0%}'} {article}"
        return f"An exception! -{rule.ending} is usually {article}"

    def table(self):
        return sorted(self.rules.values(), key=lambda r: ("fnm".index(r.gender), -r.share))
