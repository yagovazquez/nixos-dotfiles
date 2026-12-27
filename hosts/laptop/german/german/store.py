"""What the program remembers: words you know, saved cards, watched videos."""

import sqlite3
import time
from dataclasses import dataclass

from .paths import data

SCHEMA = """
CREATE TABLE IF NOT EXISTS known (word TEXT PRIMARY KEY, added REAL);
CREATE TABLE IF NOT EXISTS card (
    id INTEGER PRIMARY KEY, word TEXT, title TEXT, forms TEXT, meaning TEXT, sentence TEXT, source TEXT,
    clip TEXT, created REAL, sent INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS video (id TEXT PRIMARY KEY, title TEXT, duration INTEGER, watched REAL);
CREATE TABLE IF NOT EXISTS noun (
    word TEXT PRIMARY KEY, box INTEGER NOT NULL, due TEXT NOT NULL, seen INTEGER NOT NULL, missed INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS cloze (
    word TEXT PRIMARY KEY, box INTEGER NOT NULL, due TEXT NOT NULL, seen INTEGER NOT NULL, missed INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS round (id INTEGER PRIMARY KEY, at REAL, score INTEGER, answers INTEGER, correct INTEGER);
"""


@dataclass
class Card:
    word: str
    title: str  # with its article: "das Schloss"
    forms: str
    meaning: str
    sentence: str  # HTML, with the word in bold
    source: str
    clip: str  # audio file in clips/
    id: int | None = None


def key(word):
    return word.casefold()


class Store:
    def __init__(self, folder=None):
        self.folder = folder or data()
        self.clips = self.folder / "clips"
        self.clips.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.folder / "german.db", timeout=10, isolation_level=None)
        self.db.executescript(SCHEMA)

    def close(self):
        self.db.close()

    def known(self):
        return {word for word, in self.db.execute("SELECT word FROM known")}

    def set_known(self, word, known=True):
        if known:
            self.db.execute("INSERT OR IGNORE INTO known VALUES (?, ?)", (key(word), time.time()))
        else:
            self.db.execute("DELETE FROM known WHERE word = ?", (key(word),))

    def saved(self):
        return {key(word) for word, in self.db.execute("SELECT word FROM card")}

    def add_card(self, card):
        return self.db.execute(
            "INSERT INTO card (word, title, forms, meaning, sentence, source, clip, created)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (card.word, card.title, card.forms, card.meaning, card.sentence, card.source, card.clip, time.time()),
        ).lastrowid

    def waiting(self):
        """Cards that Anki doesn't have yet."""
        rows = self.db.execute(
            "SELECT word, title, forms, meaning, sentence, source, clip, id FROM card WHERE NOT sent ORDER BY id"
        )
        return [Card(*row) for row in rows]

    def mark_sent(self, card):
        self.db.execute("UPDATE card SET sent = 1 WHERE id = ?", (card.id,))
        self._drop_clip(card.clip)

    def remove_card(self, word):
        """Undo a card that hasn't gone to Anki yet. False if it's too late."""
        found = [c for c in self.waiting() if key(c.word) == key(word)]
        for card in found:
            self.db.execute("DELETE FROM card WHERE id = ?", (card.id,))
            self._drop_clip(card.clip)
        return bool(found)

    def _drop_clip(self, clip):
        if clip:
            (self.clips / clip).unlink(missing_ok=True)

    def watched(self):
        return {video for video, in self.db.execute("SELECT id FROM video WHERE watched IS NOT NULL")}

    def set_watched(self, video, title, duration):
        self.db.execute("INSERT OR REPLACE INTO video VALUES (?, ?, ?, ?)", (video, title, duration, time.time()))

    def nouns(self):
        """{noun: (box, due day, times seen, times missed)} for the gender game."""
        return {word: tuple(row) for word, *row in self.db.execute("SELECT word, box, due, seen, missed FROM noun")}

    def save_noun(self, word, box, due, seen, missed):
        self.db.execute("INSERT OR REPLACE INTO noun VALUES (?, ?, ?, ?, ?)", (word, box, due, seen, missed))

    def clozes(self):
        """The same for the sentences with gaps."""
        return {word: tuple(row) for word, *row in self.db.execute("SELECT word, box, due, seen, missed FROM cloze")}

    def save_cloze(self, word, box, due, seen, missed):
        self.db.execute("INSERT OR REPLACE INTO cloze VALUES (?, ?, ?, ?, ?)", (word, box, due, seen, missed))

    def add_round(self, score, answers, correct):
        self.db.execute(
            "INSERT INTO round (at, score, answers, correct) VALUES (?, ?, ?, ?)", (time.time(), score, answers, correct)
        )

    def best_score(self):
        return self.db.execute("SELECT max(score) FROM round").fetchone()[0] or 0
