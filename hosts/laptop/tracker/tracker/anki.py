"""Reads review time out of Anki, without ever writing to it."""

import json
import os
import shutil
import sqlite3
import tempfile
import time
from collections import defaultdict
from contextlib import closing
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path


@dataclass
class AnkiData:
    decks: dict[int, str] = field(default_factory=dict)
    # (day, deck id) -> [minutes, cards]; deck None means the card was deleted
    reviews: dict[tuple[date, int | None], list] = field(default_factory=dict)
    rollover: int = 4  # Anki's "next day starts at" hour
    error: str | None = None

    def per_day(self, excluded=()):
        """({day: minutes}, {day: cards}) for every deck that isn't excluded.

        Reviews of deleted cards no longer say which deck they came from. They
        count from the first day one of the wanted decks was studied.
        """
        excluded = set(excluded)
        wanted = [day for day, deck in self.reviews if deck is not None and deck not in excluded]
        first = min(wanted, default=None)
        minutes, cards = defaultdict(float), defaultdict(int)
        for (day, deck), (m, n) in self.reviews.items():
            if deck in excluded or (deck is None and (first is None or day < first)):
                continue
            minutes[day] += m
            cards[day] += n
        return dict(minutes), dict(cards)


def find_collection():
    """The collection of the most recently used Anki profile."""
    if path := os.environ.get("TRACKER_ANKI"):
        return Path(path)
    base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "Anki2"
    return max(base.glob("*/collection.anki2"), key=lambda p: p.stat().st_mtime, default=None)


def _wal(path):
    return path.with_name(path.name + "-wal")


def signature(path):
    """Changes whenever Anki saves something."""
    result = []
    for p in (path, _wal(path)) if path else ():
        try:
            st = p.stat()
            result.append((st.st_mtime_ns, st.st_size))
        except FileNotFoundError:
            result.append(None)
    return result


def _nocase(a, b):
    a, b = a.casefold(), b.casefold()
    return (a > b) - (a < b)


def _read(path):
    data = AnkiData()
    with closing(sqlite3.connect(path)) as db:
        db.create_collation("unicase", _nocase)
        data.decks = {i: name.replace("\x1f", "::") for i, name in db.execute("SELECT id, name FROM decks")}
        row = db.execute("SELECT val FROM config WHERE key = 'rollover'").fetchone()
        if row:
            data.rollover = int(json.loads(row[0]))
        shift = timedelta(hours=data.rollover)
        reviews = defaultdict(lambda: [0.0, 0])
        # Types 4 and 5 are manual/automatic rescheduling, not answers.
        # odid is the home deck of a card that sits in a filtered deck.
        for ms, taken, deck in db.execute(
            "SELECT r.id, r.time, CASE WHEN c.odid THEN c.odid ELSE c.did END"
            " FROM revlog r LEFT JOIN cards c ON c.id = r.cid WHERE r.type < 4 AND r.ease > 0"
        ):
            bucket = reviews[(datetime.fromtimestamp(ms / 1000) - shift).date(), deck]
            bucket[0] += taken / 60000
            bucket[1] += 1
        data.reviews = dict(reviews)
    return data


def load(path):
    if not path or not path.exists():
        return AnkiData(error="Anki's data wasn't found")
    problem = None
    for _ in range(3):
        # Anki may be open, so work on a copy; retry if it saved meanwhile.
        try:
            before = signature(path)
            with tempfile.TemporaryDirectory(prefix="tracker-", dir=os.environ.get("XDG_RUNTIME_DIR")) as tmp:
                copy = Path(tmp) / "collection.anki2"
                shutil.copyfile(path, copy)
                if _wal(path).exists():
                    shutil.copyfile(_wal(path), _wal(copy))
                if signature(path) == before:
                    return _read(copy)
                problem = "Anki is busy saving"
        except (sqlite3.Error, OSError, ValueError) as e:
            problem = str(e)
        time.sleep(0.1)
    return AnkiData(error=f"Couldn't read Anki: {problem}")
