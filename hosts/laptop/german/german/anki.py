"""Anki: reads which words you study, and hands new cards to Anki itself.

The collection is only ever read, from a copy. Cards go in through the
AnkiConnect add-on, so Anki has to be open for that; until then they wait.
"""

import base64
import json
import os
import re
import shutil
import sqlite3
import tempfile
import urllib.request
from contextlib import closing
from pathlib import Path

from .paths import GermanError
from .store import key

DECK = "Easy German"
MODEL = "Easy German word"
NEW_PER_DAY = 5
# Decks with German words, and which field has the word.
GERMAN_DECKS = {"Refold DE1K": 1, "Casual german": 0}

FIELDS = ["Word", "Title", "Forms", "Meaning", "Sentence", "Audio", "Source"]
FRONT = '<div class="word">{{Word}}</div><div class="sentence">{{Sentence}}</div>'
BACK = """<div class="word">{{Title}}</div><div class="forms">{{Forms}}</div>
<div class="meaning">{{Meaning}}</div><hr id="answer"><div class="sentence">{{Sentence}}</div>
{{Audio}}<div class="source">{{Source}}</div>"""
CSS = """.card { font-family: sans-serif; font-size: 20px; text-align: center; }
.word { font-size: 34px; font-weight: bold; margin: 12px; }
.sentence { margin: 14px; } .meaning { font-size: 24px; margin: 10px; }
.forms, .source { opacity: .65; } .source { font-size: 13px; margin-top: 18px; }"""


class AnkiClosed(GermanError):
    pass


def collection():
    if path := os.environ.get("GERMAN_ANKI"):
        return Path(path)
    base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "Anki2"
    return max(base.glob("*/collection.anki2"), key=lambda p: p.stat().st_mtime, default=None)


def words_in(text):
    """The words in a card's field: "die Suche / Suchaktion" -> suche, suchaktion"""
    text = re.sub(r"<[^>]+>|\[[^\]]*\]|\([^)]*\)|&nbsp;", " ", text)
    for part in re.split(r"[/,;]", text):
        part = re.sub(r"^\s*(der|die|das|sich)\s+(?=\S)", "", part.strip(), flags=re.I)
        if part and " " not in part:
            yield key(part)


def studied(path=None):
    """{word: "known" or "deck"} for your German decks; "known" is a mature card."""
    result = {}
    for word, _, interval, queue in _cards(path):
        if interval >= 21 or queue == -1 or result.get(word) == "known":
            result[word] = "known"
        else:
            result[word] = "deck"
    return result


def definitions(path=None):
    """[(word, its definitions)] for your German decks, the best known first."""
    cards = sorted(_cards(path), key=lambda c: -c[2])
    return list({word: (word, definition) for word, definition, *_ in reversed(cards)}.values())[::-1]


def learning(path=None):
    """The words of your German decks that you don't know well yet, the weakest first."""
    cards = [c for c in _cards(path) if c[2] < 21 and c[3] not in (0, -1)]  # not new, not suspended
    return list(dict.fromkeys(word for word, *_ in sorted(cards, key=lambda c: c[2])))


def _cards(path):
    """[(word, definitions, interval, queue)]"""
    path = path or collection()
    if not path or not path.exists():
        return []
    result = []
    try:
        with tempfile.TemporaryDirectory(prefix="german-", dir=os.environ.get("XDG_RUNTIME_DIR")) as tmp:
            for suffix in ("", "-wal"):
                if (part := path.with_name(path.name + suffix)).exists():
                    shutil.copyfile(part, Path(tmp) / ("collection.anki2" + suffix))
            with closing(sqlite3.connect(Path(tmp) / "collection.anki2")) as db:
                for deck, name in db.execute("SELECT id, name FROM decks").fetchall():
                    top = name.split("\x1f")[0]
                    if top not in GERMAN_DECKS and top != DECK:
                        continue
                    for fields, interval, queue in db.execute(
                        "SELECT n.flds, c.ivl, c.queue FROM cards c JOIN notes n ON n.id = c.nid"
                        " WHERE CASE WHEN c.odid THEN c.odid ELSE c.did END = ?", (deck,)
                    ):
                        fields = fields.split("\x1f")
                        definition = " | ".join(f for f in fields[7:10] if f) if top == "Refold DE1K" else ""
                        for word in words_in(fields[GERMAN_DECKS.get(top, 0)]):
                            result.append((word, definition, interval, queue))
    except (sqlite3.Error, OSError) as e:
        raise GermanError(f"Couldn't read Anki: {e}") from e
    return result


def request(action, **params):
    url = os.environ.get("GERMAN_ANKICONNECT", "http://127.0.0.1:8766")
    body = json.dumps({"action": action, "version": 6, "params": params}).encode()
    try:
        with urllib.request.urlopen(urllib.request.Request(url, body), timeout=10) as response:
            answer = json.load(response)
    except (OSError, ValueError) as e:
        raise AnkiClosed("Anki isn't open") from e
    if answer.get("error"):
        raise GermanError(f"Anki said: {answer['error']}")
    return answer["result"]


def _prepare():
    """Creates the deck and its card type the first time."""
    if DECK not in request("deckNames"):
        request("createDeck", deck=DECK)
        # Its own options, so the limit doesn't touch any other deck.
        config = request("cloneDeckConfigId", name=DECK, cloneFrom=1)
        request("setDeckConfigId", decks=[DECK], configId=config)
        options = request("getDeckConfig", deck=DECK)
        options["new"]["perDay"] = NEW_PER_DAY
        request("saveDeckConfig", config=options)
    if MODEL not in request("modelNames"):
        request(
            "createModel", modelName=MODEL, inOrderFields=FIELDS, css=CSS,
            cardTemplates=[{"Name": "Word", "Front": FRONT, "Back": BACK}],
        )


def sync(store):
    """Sends the waiting cards to Anki. Returns how many went in."""
    cards = store.waiting()
    if not cards:
        return 0
    _prepare()
    for card in cards:
        audio, clip = "", store.clips / card.clip
        if card.clip and clip.exists():
            # Anki may change the name (it makes it lowercase), so use its answer.
            name = request("storeMediaFile", filename=card.clip, data=base64.b64encode(clip.read_bytes()).decode())
            audio = f"[sound:{name}]"
        values = [card.word, card.title, card.forms, card.meaning, card.sentence, audio, card.source]
        note = {
            "deckName": DECK, "modelName": MODEL, "fields": dict(zip(FIELDS, values)), "tags": ["easy-german"],
            "options": {"allowDuplicate": False, "duplicateScope": "deck"},
        }
        try:
            request("addNote", note=note)
        except AnkiClosed:
            raise
        except GermanError as e:
            if "duplicate" not in str(e):  # already in the deck: nothing left to do
                raise
        store.mark_sent(card)
    return len(cards)
