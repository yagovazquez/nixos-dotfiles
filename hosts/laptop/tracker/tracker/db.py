"""Storage: trackers, their activities, and the amounts logged by hand.

Anki time is never copied in here; it is read from Anki's own database (anki.py).
"""

import json
import os
import sqlite3
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

COLORS = ["green", "blue", "orange", "purple", "cyan", "yellow", "red"]

SCHEMA = """
CREATE TABLE trackers (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL UNIQUE COLLATE NOCASE,
  unit TEXT NOT NULL DEFAULT 'min',
  color TEXT NOT NULL DEFAULT 'green',
  goal REAL,
  open TEXT
);
CREATE TABLE activities (
  id INTEGER PRIMARY KEY,
  tracker_id INTEGER NOT NULL REFERENCES trackers(id) ON DELETE CASCADE,
  name TEXT NOT NULL COLLATE NOCASE,
  source TEXT NOT NULL DEFAULT 'manual',
  config TEXT NOT NULL DEFAULT '{}',
  position INTEGER NOT NULL,
  UNIQUE (tracker_id, name)
);
CREATE TABLE entries (
  id INTEGER PRIMARY KEY,
  activity_id INTEGER NOT NULL REFERENCES activities(id) ON DELETE CASCADE,
  day TEXT NOT NULL,
  amount REAL NOT NULL CHECK (amount > 0),
  created TEXT NOT NULL
);
CREATE INDEX entries_activity_day ON entries (activity_id, day);
PRAGMA user_version = 1;
"""


class TrackerError(Exception):
    """A problem to show to the user as is."""


@dataclass
class Activity:
    id: int
    name: str
    source: str
    config: dict


@dataclass
class Tracker:
    id: int
    name: str
    unit: str
    color: str
    goal: float | None
    open: str | None  # what the o key starts
    activities: list[Activity]

    @property
    def manual(self):
        return [a for a in self.activities if a.source == "manual"]

    @property
    def anki(self):
        return next((a for a in self.activities if a.source == "anki"), None)


@dataclass
class Entry:
    id: int
    tracker: str
    activity: str
    unit: str
    day: date
    amount: float


def default_path():
    base = os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share"
    return Path(os.environ.get("TRACKER_DB") or Path(base) / "tracker/tracker.db")


class Store:
    def __init__(self, path=None):
        path = Path(path or default_path())
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, timeout=5)
        self.db.execute("PRAGMA foreign_keys = ON")
        version = self.db.execute("PRAGMA user_version").fetchone()[0]
        if version == 0:
            self.db.executescript("BEGIN EXCLUSIVE;" + SCHEMA + "COMMIT;")
            self.save_tracker(None, "German", ["Video", "Podcast"], anki=True)
        elif version > 1:
            raise TrackerError(f"{path} was made by a newer version of tracker")
        elif "open" not in [c[1] for c in self.db.execute("PRAGMA table_info(trackers)")]:
            # Older versions ignore the column, so user_version stays at 1.
            self.db.execute("ALTER TABLE trackers ADD COLUMN open TEXT")

    def close(self):
        self.db.close()

    def version(self):
        """Changes when another process (e.g. the command line) writes."""
        return self.db.execute("PRAGMA data_version").fetchone()[0]

    # --- trackers ---

    def trackers(self):
        activities = defaultdict(list)
        for tid, *row, config in self.db.execute(
            "SELECT tracker_id, id, name, source, config FROM activities ORDER BY position, id"
        ):
            activities[tid].append(Activity(*row, json.loads(config)))
        return [
            Tracker(*row, activities[row[0]])
            for row in self.db.execute("SELECT id, name, unit, color, goal, open FROM trackers ORDER BY id")
        ]

    def save_tracker(self, tracker, name, activities, unit="min", color="green", goal=None, anki=False, open=None):
        """Create a tracker (tracker=None) or change one. Returns its id.

        `activities` are the hand-logged ones. Swapping exactly one name for
        another renames it and keeps its entries.
        """
        name, unit = " ".join(name.split()), " ".join(unit.split()) or "min"
        activities = [" ".join(a.split()) for a in activities]
        activities = [a for a in activities if a]
        if not name:
            raise TrackerError("Give the tracker a name")
        if name.startswith("-") or name.casefold() in ("all", "list", "undo", "help"):
            raise TrackerError(f"“{name}” can't be used as a name")
        if any(t.name.casefold() == name.casefold() and (not tracker or t.id != tracker.id)
               for t in self.trackers()):
            raise TrackerError(f"There is already a tracker called {name}")
        if not activities and not anki:
            raise TrackerError("Add at least one activity")
        folded = [a.casefold() for a in activities]
        if len(set(folded)) != len(folded):
            raise TrackerError("Two activities have the same name")
        if anki and "anki" in folded:
            raise TrackerError("Anki is counted automatically; remove it from the activities")
        if anki and unit != "min":
            raise TrackerError("Anki is counted in minutes, so the unit has to be min")
        if goal is not None and goal <= 0:
            raise TrackerError("The goal has to be more than 0")

        with self.db:
            if tracker is None:
                tid = self.db.execute(
                    "INSERT INTO trackers (name, unit, color, goal, open) VALUES (?, ?, ?, ?, ?)",
                    (name, unit, color, goal, open),
                ).lastrowid
                manual, had_anki = {}, None
            else:
                tid = tracker.id
                manual = {a.name.casefold(): a for a in tracker.manual}
                had_anki = tracker.anki
                if unit != tracker.unit and self._count("tracker_id", tid):
                    raise TrackerError(f"It already has entries in {tracker.unit}, so the unit can't change")
                self.db.execute(
                    "UPDATE trackers SET name = ?, unit = ?, color = ?, goal = ?, open = ? WHERE id = ?",
                    (name, unit, color, goal, open, tid),
                )

            if had_anki and not anki:
                self.db.execute("DELETE FROM activities WHERE id = ?", (had_anki.id,))
            elif anki and not had_anki:
                self.db.execute(
                    "INSERT INTO activities (tracker_id, name, source, position) VALUES (?, 'Anki', 'anki', -1)",
                    (tid,),
                )

            gone = [a for key, a in manual.items() if key not in folded]
            new = [a for a in activities if a.casefold() not in manual]
            if len(gone) == len(new) == 1:
                self.db.execute("UPDATE activities SET name = ? WHERE id = ?", (new[0], gone[0].id))
                gone, new = [], []
            for a in gone:
                if n := self._count("activities.id", a.id):
                    raise TrackerError(f"{a.name} has {n} logged entries, so it can't be removed")
                self.db.execute("DELETE FROM activities WHERE id = ?", (a.id,))
            for a in new:
                self.db.execute(
                    "INSERT INTO activities (tracker_id, name, position) VALUES (?, ?, 0)", (tid, a)
                )
            for position, a in enumerate(activities):
                self.db.execute(
                    "UPDATE activities SET name = ?, position = ? WHERE tracker_id = ? AND name = ?",
                    (a, position, tid, a),
                )
        return tid

    def _count(self, column, value):
        return self.db.execute(
            f"SELECT count(*) FROM entries JOIN activities ON activities.id = activity_id WHERE {column} = ?",
            (value,),
        ).fetchone()[0]

    def count_entries(self, tracker):
        return self._count("tracker_id", tracker.id)

    def delete_tracker(self, tracker):
        with self.db:
            self.db.execute("DELETE FROM trackers WHERE id = ?", (tracker.id,))

    def set_excluded_decks(self, activity, deck_ids):
        config = json.dumps({**activity.config, "excluded": sorted(deck_ids)})
        with self.db:
            self.db.execute("UPDATE activities SET config = ? WHERE id = ?", (config, activity.id))

    # --- entries ---

    def add(self, activity, day, amount):
        with self.db:
            return self.db.execute(
                "INSERT INTO entries (activity_id, day, amount, created) VALUES (?, ?, ?, ?)",
                (activity.id, day.isoformat(), amount, datetime.now().isoformat(timespec="seconds")),
            ).lastrowid

    def totals(self, activity):
        return {
            date.fromisoformat(day): amount
            for day, amount in self.db.execute(
                "SELECT day, sum(amount) FROM entries WHERE activity_id = ? GROUP BY day", (activity.id,)
            )
        }

    def _entries(self, rest, args=()):
        return [
            Entry(id, tracker, activity, unit, date.fromisoformat(day), amount)
            for id, tracker, activity, unit, day, amount in self.db.execute(
                "SELECT e.id, t.name, a.name, t.unit, e.day, e.amount FROM entries e"
                " JOIN activities a ON a.id = e.activity_id JOIN trackers t ON t.id = a.tracker_id " + rest,
                args,
            )
        ]

    def entries_on(self, day, tracker=None):
        where, args = "WHERE e.day = ?", [day.isoformat()]
        if tracker:
            where, args = where + " AND t.id = ?", args + [tracker.id]
        return self._entries(where + " ORDER BY e.id", args)

    def last_entry(self):
        return next(iter(self._entries("ORDER BY e.id DESC LIMIT 1")), None)

    def delete_entry(self, entry_id):
        with self.db:
            self.db.execute("DELETE FROM entries WHERE id = ?", (entry_id,))
