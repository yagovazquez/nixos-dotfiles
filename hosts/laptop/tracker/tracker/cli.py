import argparse
import sys

from .db import Store, TrackerError
from .stats import Library, fmt, fmt_day, parse_amount, parse_day, streaks

HELP = """\
  tracker                          open the app
  tracker german                   today's summary
  tracker german podcast 25        log 25 minutes (also 1h, 1h30, 1:30)
  tracker german video 40 -d yesterday
  tracker list                     trackers and their activities
  tracker undo                     remove the last thing you logged
"""


def find(items, name, what):
    """By name, ignoring case; an unambiguous beginning is enough."""
    key = name.casefold()
    hits = [i for i in items if i.name.casefold() == key] or [
        i for i in items if i.name.casefold().startswith(key)
    ]
    if len(hits) == 1:
        return hits[0]
    names = ", ".join(i.name for i in hits or items)
    raise TrackerError(f"{'Which' if hits else 'No'} {what} “{name}”{'?' if hits else '.'} There is: {names}")


def summary(library, tracker):
    view, today = library.view(tracker), library.today()
    totals = view.totals()
    parts = []
    for s in view.series:
        if value := s.values.get(today):
            cards = f" ({fmt(s.cards[today], 'cards')})" if today in s.cards else ""
            parts.append(f"{s.name} {fmt(value, view.unit)}{cards}")
    streak = streaks(totals, today)[0]
    goal = f" of {fmt(view.goal, view.unit)}" if view.goal else ""
    return (
        f"{view.name} · {fmt_day(today, today)}: {fmt(totals.get(today, 0), view.unit)}{goal}"
        f" · streak {streak} day{'' if streak == 1 else 's'}"
        + (f"\n  {' · '.join(parts)}" if parts else "")
    )


def run(argv):
    parser = argparse.ArgumentParser(
        prog="tracker", usage="tracker [name [activity amount]] [-d DAY]", epilog=HELP,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("words", nargs="*", help=argparse.SUPPRESS)
    parser.add_argument("-d", "--day", help="the day to log on: yesterday, or like 2026-12-24")
    args = parser.parse_args(argv)
    words = args.words
    if args.day and len(words) < 3:
        parser.error("-d goes with something to log")

    store = Store()
    try:
        if not words and sys.stdout.isatty():
            from .app import TrackerApp  # slow import, only needed here

            TrackerApp(Library(store)).run()
            return
        if words == ["help"]:
            parser.print_help()
            return
        if words == ["undo"]:
            entry = store.last_entry()
            if not entry:
                raise TrackerError("Nothing has been logged yet")
            store.delete_entry(entry.id)
            print(f"Removed {entry.tracker} {entry.activity} {fmt(entry.amount, entry.unit)}"
                  f" from {fmt_day(entry.day)}")
            return
        trackers = store.trackers()
        if words == ["list"]:
            for t in trackers:
                names = [a.name + (" (automatic)" if a.source != "manual" else "") for a in t.activities]
                print(f"{t.name}: {', '.join(names)}")
            return

        library = Library(store)
        if library.anki.error and any(t.anki for t in trackers):
            print(library.anki.error, file=sys.stderr)
        if not words:
            print("\n".join(summary(library, t) for t in trackers))
            return
        tracker = find(trackers, words[0], "tracker")
        if len(words) == 2:
            raise TrackerError(f"How much? For example: tracker {words[0]} {words[1]} 25")
        if len(words) > 2:
            activity = find(tracker.activities, words[1], "activity")
            if activity.source == "anki":
                raise TrackerError("Anki is counted automatically")
            amount = parse_amount(" ".join(words[2:]), tracker.unit)
            day = parse_day(args.day or "today", library.today())
            store.add(activity, day, amount)
            print(f"Logged {activity.name} {fmt(amount, tracker.unit)} on {fmt_day(day, library.today())}")
        print(summary(library, tracker))
    finally:
        store.close()


def main():
    try:
        run(sys.argv[1:])
    except TrackerError as e:
        sys.exit(f"tracker: {e}")
