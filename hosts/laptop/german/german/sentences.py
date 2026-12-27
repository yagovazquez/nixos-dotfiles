"""Sentences with a gap, from tatoeba.org (CC BY 2.0), for `luecken`.

Only German written by native speakers, with an English translation.
"""

import bz2
import json
import random
import re
import sqlite3
import urllib.request
from contextlib import closing
from dataclasses import dataclass

from . import captions as cc
from .dictionary import Dictionary, _frequency, short
from .paths import GermanError, data
from .session import look_up
from .store import key

URL = "https://downloads.tatoeba.org/exports/per_language/"
FILES = {
    "users": "deu/deu_user_languages.tsv.bz2", "german": "deu/deu_sentences_detailed.tsv.bz2",
    "links": "deu/deu-eng_links.tsv.bz2", "english": "eng/eng_sentences.tsv.bz2",
}
SCHEMA = """
CREATE TABLE sentence (id INTEGER PRIMARY KEY, text TEXT, english TEXT, rarest REAL, length INTEGER, names INTEGER);
CREATE TABLE gap (word TEXT, key TEXT, sentence INTEGER, at INTEGER, form TEXT, sign TEXT);
CREATE TABLE form (sign TEXT, word TEXT, form TEXT, zipf REAL, meanings TEXT, PRIMARY KEY (sign, word, form)) WITHOUT ROWID;
CREATE TABLE grammar (sentence INTEGER, at INTEGER, form TEXT, options TEXT);
CREATE TABLE word (word TEXT PRIMARY KEY, key TEXT, zipf REAL, sentences INTEGER) WITHOUT ROWID;
"""
SHORTEST, LONGEST = 4, 12  # words
RAREST = 3.0  # Zipf frequency; sentences with rarer words are left out
OPEN = {"noun", "verb", "adj", "adv"}
# Too common or too vague to ask for.
SKIP = set("sein haben werden können müssen sollen wollen dürfen mögen lassen nicht auch so da dann nur noch schon sehr"
           " hier dort wo wie wann warum ja nein doch mal eben halt einmal ein kein viel mehr".split())
UGLY = re.compile(
    r"\b(sex\w*|rap(e|ed|ist)|suicid\w*|kill\w*|murder\w*|hitler|nazi\w*|fuck\w*|shit\w*|bitch\w*|whore\w*|naked|nude|"
    r"penis|vagina|breasts?|condoms?|porn\w*|prostitut\w*|terroris\w*|bomb\w*|jews?|slut\w*|ass(hole)?|fart\w*|pee(ing)?|corpse\w*)\b",
    re.I,
)
NAMES = re.compile(r"\b(Tom|Maria|Mary|Johannes|John)s?\b")  # they are in one of every four sentences
PER_WORD, GRAMMAR = 40, 15000  # the easiest ones that are kept
DEFINITE = "der die das den dem des".split()
ENDINGS = ["", "e", "en", "em", "er", "es"]
STEMS = re.compile(r"(ein|kein|mein|dein|sein|ihr|unser)(e|en|em|er|es)?")
PRONOUNS = [["ich", "mich", "mir"], ["du", "dich", "dir"], ["er", "ihn", "ihm"], ["wer", "wen", "wem"]]
OLD = re.compile(r"\b(da|mu|mü|wu|wü|lä|gewi|bi|hä|pa|fa)ß(t|te|ten|test|chen|lich)?\b", re.I)  # spelling before 1996
SUBJECTS = {"ich", "du", "er", "wer"}  # too easy to ask for


def path():
    return data() / "sentences.db"


def _rows(file):
    with bz2.open(file, "rt", encoding="utf-8") as lines:
        for line in lines:
            yield line.rstrip("\n").split("\t")


def sign(entry, form):
    """What the other options need to have in common with a word, so that the
    form doesn't give the answer away: gender and number, or the ending."""
    if entry.pos == "noun":
        return f"noun {entry.gender} {'' if form == entry.word else 'plural' if form == entry.forms else form[-1]}"
    if entry.pos == "verb":
        if form == entry.word:
            return "verb infinitive"
        if entry.forms and form == entry.forms.split()[-1]:
            return "verb participle"
        return "verb " + (re.search(r"(st|ten|te|en|t|e|)$", form)[0])
    if entry.pos == "adj":
        return "adj " + (form[len(entry.word):] if form.startswith(entry.word) else form[-2:])
    return entry.pos


CASES = {
    "m": {"": "Nominativ", "er": "Nominativ", "en": "Akkusativ", "em": "Dativ", "es": "Genitiv"},
    "f": {"e": "Nominativ/Akkusativ", "er": "Dativ/Genitiv"},
    "n": {"": "Nominativ/Akkusativ", "em": "Dativ", "es": "Genitiv"},
}
ARTICLE_ENDINGS = {"der": "er", "die": "e", "das": "", "den": "en", "dem": "em", "des": "es"}


def explain(article, entry, noun):
    """den + Hund -> "der Hund, Akkusativ" """
    form = article.lower()
    ending = ARTICLE_ENDINGS.get(form)
    if ending is None:
        stem = STEMS.fullmatch(form)
        if not stem:
            return ""
        ending = stem[2] or ""
    singular = noun == entry.word or (ending == "es" and noun in (entry.word + "s", entry.word + "es"))
    if singular and (case := CASES.get(entry.gender, {}).get(ending)):
        return f"{entry.title}, {case}"
    return f"{entry.title}, Plural" if noun == entry.forms or not singular and ending in ("e", "en") else entry.title


def _grammar(sentence, found, at):
    """The options for an article or pronoun, or None if several could be right."""
    token = sentence[at].text  # with punctuation it isn't in front of its noun
    form = token.lower()
    for family in PRONOUNS:
        if sentence[at].core.lower() in family:
            return None if sentence[at].core.lower() in SUBJECTS else family
    noun = next((i for i in range(at + 1, min(at + 3, len(sentence))) if found[i] and found[i][0].pos == "noun"), None)
    if noun is None or any(not found[i] or found[i][0].pos != "adj" for i in range(at + 1, noun)):
        return None
    if form in DEFINITE:
        return DEFINITE
    if stem := STEMS.fullmatch(form):
        return [stem[1] + e for e in ENDINGS] if stem[1] != "unser" else None
    return None


def analyse(german, english, dictionary):
    """(sentence row, gaps, grammar gaps), or None if the sentence isn't good enough."""
    tokens = german.split()
    if not SHORTEST <= len(tokens) <= LONGEST or NAMES.search(german) or OLD.search(german) or UGLY.search(english) or re.search(r"[\d„“\"»«():;/–—]| - ", german):
        return None
    sentences = cc.sentences([cc.Word(t, 0, 0) for t in tokens])
    if len(sentences) != 1 or not re.search(r"[.!?]$", german):
        return None
    (sentence, found), = look_up(sentences, dictionary)
    rarest, names, gaps, grammar = 9.0, 0, [], []
    for at, (word, options) in enumerate(zip(sentence, found)):
        if not options:
            if word.core[:1].isupper():
                names += 1
                continue
            return None
        entry = options[0]
        if entry.pos == "name":
            names += 1
            continue
        zipf = _frequency(entry.word)
        rarest = min(rarest, zipf)
        if entry.pos in OPEN and entry.word not in SKIP and len(entry.word) > 2:
            form = word.core if entry.pos == "noun" else word.core.lower()
            gaps.append((entry, at, form, zipf))
        if family := _grammar(sentence, found, at):
            grammar.append((at, word.core.lower(), family))
    if rarest < RAREST or names > 1:
        return None
    return (german, english, rarest, len(tokens), names), gaps, grammar


def build(files, target, progress=lambda done: None, dictionary=None):
    dictionary = dictionary or Dictionary()
    # Some rows go on in the next line, because of what people wrote about themselves.
    native = {row[2] for row in _rows(files["users"]) if len(row) > 2 and row[:2] == ["deu", "5"] and row[2]}
    links = {}
    for german, english in _rows(files["links"]):
        links.setdefault(int(german), []).append(int(english))
    german = {
        int(row[0]): row[2] for row in _rows(files["german"]) if row[3] in native and int(row[0]) in links
    }
    wanted = {e for g in german for e in links[g]}
    english = {int(row[0]): row[2] for row in _rows(files["english"]) if int(row[0]) in wanted}
    progress(0.1)
    partial = target.with_suffix(".partial")
    partial.unlink(missing_ok=True)
    with closing(sqlite3.connect(partial)) as db:
        db.executescript("PRAGMA journal_mode = OFF; PRAGMA synchronous = OFF;" + SCHEMA)
        said = set()
        for number, (ident, text) in enumerate(german.items()):
            if number % 2000 == 0:
                progress(0.1 + 0.85 * number / len(german))
            translation = next((english[e] for e in links[ident] if e in english), None)
            if not translation or text in said or not (good := analyse(text, translation, dictionary)):
                continue
            said.add(text)
            row, gaps, grammar = good
            db.execute("INSERT INTO sentence VALUES (?, ?, ?, ?, ?, ?)", (ident, *row))
            for entry, at, form, zipf in gaps:
                kind = sign(entry, form)
                db.execute("INSERT INTO gap VALUES (?, ?, ?, ?, ?, ?)", (entry.word, key(entry.word), ident, at, form, kind))
                db.execute("INSERT OR IGNORE INTO form VALUES (?, ?, ?, ?, ?)", (
                    kind, entry.word, form, zipf, json.dumps(entry.glosses[:5], ensure_ascii=False)))
                db.execute("INSERT INTO word VALUES (?, ?, ?, 1) ON CONFLICT DO UPDATE SET sentences = sentences + 1",
                           (entry.word, key(entry.word), zipf))
            for at, form, family in grammar:
                db.execute("INSERT INTO grammar VALUES (?, ?, ?, ?)", (ident, at, form, " ".join(family)))
        # Keep the easiest sentences of each word, those without names first.
        db.executescript(f"""
            CREATE TEMP TABLE best AS SELECT rowid AS gap, sentence FROM (
                SELECT gap.rowid, gap.sentence, row_number() OVER (
                    PARTITION BY word ORDER BY names, min(rarest, 5) DESC, abs(length - 7), sentence) AS place
                FROM gap JOIN sentence ON sentence.id = gap.sentence) WHERE place <= {PER_WORD};
            DELETE FROM gap WHERE rowid NOT IN (SELECT gap FROM best);
            DELETE FROM grammar WHERE rowid NOT IN (
                SELECT grammar.rowid FROM grammar JOIN sentence ON sentence.id = grammar.sentence
                WHERE names = 0 AND rarest >= 4.3 ORDER BY random() LIMIT {GRAMMAR});
            DELETE FROM sentence WHERE id NOT IN (SELECT sentence FROM gap UNION SELECT sentence FROM grammar);
        """)
        db.executescript("CREATE INDEX gap_word ON gap (word); CREATE INDEX word_key ON word (key); ANALYZE;")
        db.commit()
        db.execute("VACUUM")
    partial.replace(target)
    progress(1)


def install(progress=lambda step, done: None):
    """Downloads the sentences once (about 45 MB) and prepares them."""
    folder = data() / "tatoeba"
    folder.mkdir(exist_ok=True)
    files = {name: folder / url.split("/")[-1] for name, url in FILES.items()}
    try:
        for number, (name, file) in enumerate(files.items()):
            if file.exists():
                continue
            partial = file.with_suffix(".partial")
            with urllib.request.urlopen(URL + FILES[name], timeout=30) as response, partial.open("wb") as out:
                size, done = int(response.headers.get("Content-Length") or 0), 0
                while chunk := response.read(1 << 18):
                    out.write(chunk)
                    done += len(chunk)
                    progress(f"Downloading the sentences ({number + 1} of {len(files)})", done / size if size else 0)
            if size and done != size:
                raise GermanError("The download was cut off. Try again.")
            partial.replace(file)
    except OSError as e:
        raise GermanError(f"Couldn't download the sentences: {e}") from e
    build(files, path(), lambda done: progress("Preparing the sentences (one or two minutes)", done))
    for file in files.values():
        file.unlink()
    folder.rmdir()


@dataclass
class Task:
    """A question: the sentence, which of its words is missing, and the options."""

    text: str
    english: str
    at: int
    answer: str
    options: list[str]
    word: str = ""  # its dictionary form; nothing for grammar

    @property
    def gap(self):
        tokens = self.text.split()
        core = cc.Word(tokens[self.at], 0, 0).core
        tokens[self.at] = tokens[self.at].replace(core, "_____", 1)
        return " ".join(tokens)


def _content(text):
    return {w[:5] for w in re.findall(r"[a-z]{3,}", text.lower())} - {"the", "somet", "someo", "with", "from", "for", "and", "one", "used"}


class Sentences:
    def __init__(self, file=None, rng=None):
        file = file or path()
        if not file.exists():
            raise GermanError("The sentences aren't installed yet.")
        self.db = sqlite3.connect(f"file:{file}?mode=ro", uri=True, check_same_thread=False)
        self.random = rng or random.Random()

    def words(self, keys):
        """The words to ask for, given how they are in Anki ("treppe" -> Treppe)."""
        found = []
        for k in keys:
            row = self.db.execute("SELECT word FROM word WHERE key = ? ORDER BY sentences DESC LIMIT 1", (k,)).fetchone()
            if row and row[0] not in found:
                found.append(row[0])
        return found

    def common(self, easiest=5.1):
        """Words by how often they are used, leaving out the very first ones."""
        rows = self.db.execute("SELECT word FROM word WHERE zipf <= ? AND sentences >= 3 ORDER BY zipf DESC", (easiest,))
        return [word for word, in rows]

    def grammar(self, count):
        rows = self.db.execute("SELECT rowid FROM grammar ORDER BY random() LIMIT ?", (count,))
        return [number for number, in rows]

    def grammar_task(self, number):
        row = self.db.execute(
            "SELECT text, english, at, form, options FROM grammar JOIN sentence ON id = sentence WHERE grammar.rowid = ?",
            (number,)).fetchone()
        if not row:
            return None
        text, english, at, form, options = row
        others = [o for o in options.split() if o != form]
        return self._task(text, english, at, form, self.random.sample(others, min(3, len(others))))

    def word_task(self, word, turn):
        """Another sentence each time, the easiest first."""
        rows = self.db.execute(
            "SELECT text, english, at, form, sign FROM gap JOIN sentence ON id = sentence WHERE word = ?"
            " ORDER BY names, min(rarest, 5) DESC, abs(length - 7), id LIMIT 12", (word,)).fetchall()
        if not rows:
            return None
        text, english, at, form, sign = rows[turn % len(rows)]
        task = self._task(text, english, at, form, self._others(word, form, sign, english))
        task.word = word
        return task

    def _others(self, word, form, sign, english):
        """Three wrong options that look like the right one but don't fit the translation."""
        rows = self.db.execute("SELECT word, form, zipf, meanings FROM form WHERE sign = ?", (sign,)).fetchall()
        mine = next((r for r in rows if r[0] == word), (word, form, 4.5, "[]"))
        avoid = _content(mine[3]) | _content(english)
        self.random.shuffle(rows)
        rows.sort(key=lambda r: abs(r[2] - mine[2]) > 0.7)  # about as common as the right one
        chosen = []
        for other, its_form, _, meanings in rows:
            if other == word or its_form in (form, *chosen) or _content(" ".join(map(short, json.loads(meanings)))) & avoid:
                continue
            chosen.append(its_form)
            if len(chosen) == 3:
                break
        return chosen

    def _task(self, text, english, at, form, others):
        options = [form, *others]
        self.random.shuffle(options)
        if at == 0:
            form, options = form[:1].upper() + form[1:], [o[:1].upper() + o[1:] for o in options]
        return Task(text, english, at, form, options)
