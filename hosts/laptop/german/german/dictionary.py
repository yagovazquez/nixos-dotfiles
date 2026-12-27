"""Offline German-English dictionary, built from Wiktionary (kaikki.org)."""

import gzip
import json
import os
import re
import sqlite3
import sys
import urllib.request
from contextlib import closing, redirect_stderr
from dataclasses import asdict, dataclass, field
from itertools import batched
from multiprocessing import get_context

from .paths import GermanError, data

URL = "https://kaikki.org/dictionary/German/kaikki.org-dictionary-German.jsonl.gz"
SKIP = {"character", "suffix", "prefix", "symbol", "punct", "interfix", "infix", "circumfix", "proverb"}
ARTICLES = {"m": "der", "f": "die", "n": "das"}
SMALL = {"pron", "det", "article", "prep", "conj", "particle", "contraction", "num"}
PREFERRED = {"weiß": "wissen"}  # "ich weiß", far more often than the colour
SCHEMA = """
CREATE TABLE entry (id INTEGER PRIMARY KEY, word TEXT, pos TEXT, gender TEXT, forms TEXT, glosses TEXT);
CREATE TABLE form (form TEXT, word TEXT, pos TEXT, PRIMARY KEY (form, word, pos)) WITHOUT ROWID;
"""


@dataclass
class Entry:
    word: str
    pos: str
    gender: str = ""  # "m", "f", "n", "m/n", "pl" or nothing
    forms: str = ""  # plural of a noun, main forms of a verb
    glosses: list[str] = field(default_factory=list)

    @property
    def article(self):
        return "/".join(ARTICLES[g] for g in self.gender.split("/") if g in ARTICLES)

    @property
    def title(self):
        return f"{self.article} {self.word}".strip()

    def asdict(self):
        return asdict(self) | {"article": self.article}


def path():
    return data() / "dictionary.db"


def _tagged(raw, *tags):
    for f in raw.get("forms", []):
        if set(f.get("tags", [])) == set(tags) and f.get("form") not in (None, "", "-"):
            return f["form"]
    return ""


def _bases(sense):
    """The words this sense is only a form of; "im" (in dem) stands on its own."""
    found = [b["word"] for b in sense.get("form_of") or sense.get("alt_of") or [] if b.get("word")]
    return [] if any(" " in word for word in found) else found


def _entry(raw):
    glosses = []
    for sense in raw.get("senses", []):
        if _bases(sense) or not sense.get("glosses"):
            continue
        # A sub-sense repeats its parent first; the last one is the precise one.
        gloss = sense["glosses"][-1].strip()
        if gloss and gloss not in glosses:
            old = {"obsolete", "archaic", "dated", "historical", "rare"} & set(sense.get("tags", []))
            glosses.append(gloss if not old else f"({sorted(old)[0]}) {gloss}")
    glosses.sort(key=lambda g: g.startswith(("(obs", "(arch", "(dated", "(hist", "(rare")))
    if not glosses:
        return None
    word, pos = raw["word"], raw.get("pos", "")
    head = (raw.get("head_templates") or [{}])[0].get("expansion", "")
    gender = forms = ""
    if pos in ("noun", "name"):
        found = re.match(re.escape(word) + r" ((?:[mfn]|pl)\b(?:(?:,| or) [mfn]\b)*)", head)
        gender = re.sub(r",? or |, ", "/", found.group(1)) if found else ""
        forms = _tagged(raw, "plural")
    elif pos == "verb":
        present = _tagged(raw, "present", "singular", "third-person")
        past, participle = _tagged(raw, "past"), _tagged(raw, "participle", "past")
        if past and participle:
            helper = "ist" if re.search(r"auxiliary sein", head) else "hat"
            forms = ", ".join(filter(None, (present, past, f"{helper} {participle}")))
    return Entry(word, pos, gender, forms, glosses[:8])


def _parse(lines):
    """One batch of raw entries -> rows for both tables."""
    entries, forms = [], set()
    for line in lines:
        raw = json.loads(line)
        word, pos = raw.get("word", ""), raw.get("pos", "")
        if not word or pos in SKIP:
            continue
        forms.update(
            (word, base, pos) for sense in raw.get("senses", []) for base in _bases(sense) if base != word
        )
        if entry := _entry(raw):
            entries.append((word, pos, entry.gender, entry.forms, json.dumps(entry.glosses, ensure_ascii=False)))
            if pos in ("noun", "verb", "adj"):  # a pronoun's table lists all the other pronouns
                forms.update(
                    (f["form"], word, pos)
                    for f in raw.get("forms", [])
                    if re.fullmatch(r"[^\W\d_]{2,}", f.get("form", "")) and f["form"] != word
                    and not {"table-tags", "inflection-template", "auxiliary", "class"} & set(f.get("tags", []))
                )
    return entries, forms


def build(source, target, progress=lambda done: None):
    """Reads the .jsonl.gz at `source` into a small database at `target`."""
    size = source.stat().st_size
    partial = target.with_suffix(".partial")
    partial.unlink(missing_ok=True)
    workers = max(1, min(4, (os.cpu_count() or 2) - 1))
    # "spawn": forking a program that already runs threads (the app) can hang.
    # The app replaces stderr with something new processes can't inherit.
    with redirect_stderr(sys.__stderr__):
        pool = get_context("spawn").Pool(workers)
    with pool, closing(sqlite3.connect(partial)) as db, source.open("rb") as compressed:
        db.executescript("PRAGMA journal_mode = OFF; PRAGMA synchronous = OFF;" + SCHEMA)
        waiting = []

        def store(result):
            entries, forms = result.get()
            db.executemany("INSERT INTO entry (word, pos, gender, forms, glosses) VALUES (?, ?, ?, ?, ?)", entries)
            db.executemany("INSERT OR IGNORE INTO form VALUES (?, ?, ?)", forms)

        for lines in batched(gzip.open(compressed, "rb"), 4000):
            waiting.append(pool.apply_async(_parse, (lines,)))
            if len(waiting) > workers * 2:  # don't read the whole file into memory
                store(waiting.pop(0))
            progress(compressed.tell() / size)
        for result in waiting:
            store(result)
        db.execute("CREATE INDEX entry_word ON entry (word)")
        db.commit()
    partial.replace(target)


def install(progress=lambda step, done: None):
    """Downloads the dictionary once (about 100 MB) and prepares it."""
    download, partial = data() / "dictionary.jsonl.gz", data() / "dictionary.jsonl.gz.partial"
    try:
        if not download.exists():  # it's kept if preparing it failed
            with urllib.request.urlopen(URL, timeout=30) as response, partial.open("wb") as out:
                size, done = int(response.headers.get("Content-Length") or 0), 0
                while chunk := response.read(1 << 18):
                    out.write(chunk)
                    done += len(chunk)
                    progress("Downloading the dictionary", done / size if size else 0)
            if size and done != size:
                raise GermanError("The dictionary download was cut off. Try again.")
            partial.replace(download)
    except OSError as e:
        raise GermanError(f"Couldn't download the dictionary: {e}") from e
    finally:
        partial.unlink(missing_ok=True)
    build(download, path(), lambda done: progress("Preparing the dictionary", done))
    download.unlink()


class Dictionary:
    def __init__(self, file=None):
        file = file or path()
        if not file.exists():
            raise GermanError("The dictionary isn't installed yet. Run: german setup")
        self.db = sqlite3.connect(f"file:{file}?mode=ro", uri=True, check_same_thread=False)
        self.cache = {}

    def _entries(self, word, pos=None):
        rows = self.db.execute(
            "SELECT word, pos, gender, forms, glosses FROM entry WHERE word = ? AND (? IS NULL OR pos = ?) ORDER BY id",
            (word, pos, pos),
        )
        return [Entry(w, p, g, f, json.loads(s)) for w, p, g, f, s in rows]

    def _find(self, token):
        """Entries for exactly this spelling, or for the word it is a form of."""
        found = self._entries(token)
        for word, pos in self.db.execute("SELECT word, pos FROM form WHERE form = ?", (token,)).fetchall():
            for entry in self._entries(word, pos) or self._entries(word):
                if entry not in found:
                    found.append(entry)
        return found

    def _compound(self, token):
        """Lastenrad -> Lasten + Rad: German joins nouns freely."""
        for cut in range(3, len(token) - 2):
            tail = token[cut:].capitalize()
            ends = [e for e in self._find(tail) if e.pos == "noun"]
            if not ends:
                continue
            head = token[:cut]
            for joint in ("", "s", "es", "n", "en"):
                if joint and not head.endswith(joint):
                    continue
                stem = head[: len(head) - len(joint)] if joint else head
                if len(stem) >= 3 and (starts := self._find(stem.lower()) + self._find(stem.capitalize())):
                    end = ends[0]
                    start = next((e for e in starts if e.pos in ("prep", "noun")), starts[0])
                    whole = token[:cut] + end.word.lower()
                    plural = token[:cut] + end.forms.lower() if end.forms else ""
                    gloss = f"{start.word} ({short(start.glosses[0])}) + {end.word} ({short(end.glosses[0])})"
                    return [Entry(whole, "noun", end.gender, plural, [gloss])]
        return []

    def lookup(self, token, first=False):
        """Entries for a word as it was said, most likely one first.

        `first`: it starts the sentence, so its capital letter means nothing.
        """
        if (token, first) not in self.cache:
            self.cache[token, first] = self._lookup(token, first)
        return self.cache[token, first]

    def _lookup(self, token, first):
        if not re.search(r"[^\W\d_]", token):
            return []
        spellings = [token]
        if first or token.isupper():
            spellings += [token.lower(), token.capitalize()]
        elif token[:1].isupper():
            spellings.append(token.lower())
        found = []
        for spelling in dict.fromkeys(spellings):
            found += [e for e in self._find(spelling) if e not in found]
        if not found and re.search(r"['’`]", token):  # geht's, brauch's
            return self.lookup(re.split(r"['’`]", token)[0], first)
        if not found and token[:1].isupper() and len(token) > 6:
            found = self._compound(token)
        if not found and (longer := re.sub(r"^r(?=um|aus|ein|auf|unter|über)", "her", token)) != token:
            return self.lookup(longer, first)  # rumgefahren -> herumgefahren
        if not found and len(token) > 5 and (stem := re.sub(r"e[nmrs]?$", "", token)) != token:
            return self.lookup(stem, first)  # geparkten -> geparkt
        noun = token[:1].isupper() and not first

        def score(entry):
            is_noun = entry.pos in ("noun", "name")
            return (
                _frequency(entry.word)
                + (4 if noun == is_noun and not first else 0)
                + (0.5 if entry.pos in SMALL else 0.2 if entry.pos == "verb" else 0)
                + (1.5 if entry.pos in SMALL and entry.word == token.lower() else 0)
                + (1 if first and entry.word == token.lower() else 0)  # "Ja, genau" isn't "das Ja"
                + (3 if PREFERRED.get(token.lower()) == entry.word else 0)
                - (3 if entry.pos == "name" else 0)
                - (2 if entry.glosses[0].startswith("(") and re.match(r"\((obs|arch|dated|hist|rare)", entry.glosses[0]) else 0)
            )

        return sorted(found, key=score, reverse=True)

    def separable(self, verb, particle):
        """ich fange ... an -> anfangen"""
        return [e for e in self._entries(particle.lower() + verb, "verb")]


def short(gloss):
    return re.split(r"[;,(]", gloss)[0].strip() or gloss


def _frequency(word):
    from wordfreq import zipf_frequency  # slow to load, and saving a card doesn't need it

    return zipf_frequency(word, "de")
