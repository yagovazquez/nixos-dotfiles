"""Everything computed from the raw amounts: what each view shows, colors, streaks."""

import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from . import anki
from .db import COLORS, TrackerError

DAY = timedelta(days=1)
# Until there are two weeks of data, missing days count as this many minutes,
# so that the very first days don't set the scale on their own.
PRIOR_DAYS, PRIOR_MINUTES = 14, 30


@dataclass
class Series:
    """One line of a day's split: an activity, or a tracker in the All view."""

    name: str
    color: str
    values: dict[date, float]
    cards: dict[date, int] = field(default_factory=dict)
    unit: str = "min"


@dataclass
class Scale:
    """Turns an amount into a shade from 0 (nothing) to 5."""

    reference: float
    is_goal: bool

    def level(self, value):
        if value <= 0:
            return 0
        steps = (0.25, 0.5, 0.75, 1) if self.is_goal else (0.4, 0.8, 1.2, 1.6)
        return 1 + sum(value >= self.reference * s for s in steps)


@dataclass
class View:
    name: str
    unit: str
    color: str
    goal: float | None
    series: list[Series]

    def pick(self, index):
        """Only one of the series, in its own color and on its own scale."""
        s = self.series[index]
        return View(s.name, self.unit, s.color, None, [s])

    def by_cards(self):
        s = self.series[0]
        return View(s.name, "cards", s.color, None, [Series(s.name, s.color, s.cards, unit="cards")])

    def totals(self):
        """Per day. In the All view, trackers that don't count minutes stay out of the sum."""
        result = defaultdict(float)
        for s in self.series:
            if s.unit != self.unit:
                continue
            for day, value in s.values.items():
                result[day] += value
        return {day: value for day, value in result.items() if value > 0}


def average(totals, today):
    """Mean of the days with something in them over the last year, today aside."""
    past = [v for d, v in totals.items() if today - 365 * DAY <= d < today]
    return sum(past) / len(past) if past else None


def scale(view, totals, today):
    if view.goal:
        return Scale(view.goal, True)
    past = [v for d, v in totals.items() if today - 365 * DAY <= d < today]
    if view.unit == "min" and len(past) < PRIOR_DAYS:
        past += [PRIOR_MINUTES] * (PRIOR_DAYS - len(past))
    return Scale(sum(past) / len(past) if past else totals.get(today, 1), False)


def streaks(totals, today):
    """(current, longest). Today not being done yet doesn't break the current one."""
    day = today if today in totals else today - DAY
    current = 0
    while day in totals:
        current, day = current + 1, day - DAY
    longest = run = 0
    previous = None
    for day in sorted(totals):
        run = run + 1 if previous and day - previous == DAY else 1
        longest, previous = max(longest, run), day
    return current, longest


class Library:
    """The store and Anki together, reloaded only when something changed."""

    def __init__(self, store, collection=None):
        self.store = store
        self.path = collection or anki.find_collection()
        self.signature = None
        self.anki = anki.AnkiData()
        self.refresh()

    def refresh(self):
        """True if Anki or another process brought something new."""
        changed = self.store.version() != getattr(self, "store_version", None)
        self.store_version = self.store.version()
        signature = anki.signature(self.path)
        if signature != self.signature or self.anki.error:
            fresh = anki.load(self.path)
            if fresh.error and self.anki.reviews:
                self.anki.error = fresh.error  # keep showing the last good read
            else:
                self.anki = fresh
            self.signature = signature
            changed = True
        return changed

    def today(self):
        """Like Anki, a day lasts until 4 in the morning."""
        return (datetime.now() - timedelta(hours=self.anki.rollover)).date()

    def view(self, tracker):
        colors = [c for c in ("blue", "orange", "purple", "cyan", "yellow", "red", "green") if c != tracker.color]
        series = []
        for i, a in enumerate(tracker.activities):
            color = colors[i % len(colors)]
            if a.source == "anki":
                minutes, cards = self.anki.per_day(a.config.get("excluded", ()))
                series.append(Series(a.name, color, minutes, cards))
            else:
                series.append(Series(a.name, color, self.store.totals(a), unit=tracker.unit))
        return View(tracker.name, tracker.unit, tracker.color, tracker.goal, series)

    def all_view(self, trackers):
        """One series per tracker."""
        return View("All", "min", COLORS[0], None, [
            Series(t.name, t.color, self.view(t).totals(), unit=t.unit) for t in trackers
        ])


# --- text ---


def fmt(value, unit="min"):
    if unit == "min":
        if 0 < value < 1:
            return "<1 min"
        minutes = round(value)
        if minutes < 60:
            return f"{minutes} min"
        return f"{minutes // 60}h {minutes % 60:02}m" if minutes % 60 else f"{minutes // 60}h"
    if unit == "cards":
        return f"{round(value)} card" + ("" if round(value) == 1 else "s")
    return f"{round(value, 1):g} {unit}"


def fmt_day(day, today=None):
    text = f"{day:%a} {day.day} {day:%b}"
    return text if today and day.year == today.year else f"{text} {day.year}"


def parse_amount(text, unit="min"):
    """25, 25m, 1h, 1h30, 1.5h or 1:30 for minutes; a plain number otherwise."""
    clean = re.sub(r"\s+", "", text.casefold()).replace(",", ".")
    number = r"\d+(?:\.\d+)?"
    value = None
    if unit == "min":
        if m := re.fullmatch(rf"({number})(?:m|min|mins|minutes?)?", clean):
            value = float(m[1])
        elif m := re.fullmatch(r"(\d+)(?:h|:)([0-5]?\d)m?(?:in)?", clean):
            value = int(m[1]) * 60 + int(m[2])
        elif m := re.fullmatch(rf"({number})(?:h|hours?)", clean):
            value = float(m[1]) * 60
    elif m := re.fullmatch(number, clean.removesuffix(re.sub(r"\s+", "", unit.casefold()))):
        value = float(m[0])
    if value is None:
        hint = "25, 1h or 1h30" if unit == "min" else f"5 or 7.5 ({unit})"
        raise TrackerError(f"“{text}” isn't an amount; write it like {hint}")
    if value <= 0:
        raise TrackerError("The amount has to be more than 0")
    if unit == "min" and value > 24 * 60:
        raise TrackerError("That's more than 24 hours")
    return value


def parse_day(text, today):
    if text == "today":
        return today
    if text == "yesterday":
        return today - DAY
    try:
        day = date.fromisoformat(text)
    except ValueError:
        raise TrackerError(f"“{text}” isn't a date; use yesterday or {today.isoformat()}") from None
    if day > today:
        raise TrackerError("That day hasn't come yet")
    return day
