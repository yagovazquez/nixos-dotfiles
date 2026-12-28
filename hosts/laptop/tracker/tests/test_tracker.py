import sqlite3
import time
from datetime import date, datetime, timedelta

import pytest

from tracker import anki, cli
from tracker.app import AddEntry, Confirm, Decks, EditTracker, Heatmap, Main, TrackerApp
from tracker.db import SCHEMA, Store, TrackerError
from tracker.stats import Library, Scale, average, fmt, parse_amount, parse_day, streaks

D = timedelta(days=1)


def ms(day, hour=12):
    return int(datetime(day.year, day.month, day.day, hour).timestamp() * 1000)


@pytest.fixture
def collection(tmp_path):
    path = tmp_path / "collection.anki2"
    db = sqlite3.connect(path)
    db.create_collation("unicase", anki._nocase)
    db.executescript("""
      CREATE TABLE decks (id INTEGER PRIMARY KEY NOT NULL, name TEXT NOT NULL COLLATE unicase);
      CREATE UNIQUE INDEX idx_decks_name ON decks (name);
      CREATE TABLE config (key TEXT PRIMARY KEY, val BLOB);
      CREATE TABLE cards (id INTEGER PRIMARY KEY, did INTEGER, odid INTEGER);
      CREATE TABLE revlog (id INTEGER PRIMARY KEY, cid INTEGER, ease INTEGER, time INTEGER, type INTEGER);
      INSERT INTO config VALUES ('rollover', CAST('4' AS BLOB));
      INSERT INTO decks VALUES (1, 'Deutsch'), (2, 'English' || char(31) || 'Words'), (3, 'Filtered');
      INSERT INTO cards VALUES (10, 1, 0), (20, 2, 0), (30, 3, 1);
    """)
    db.commit()
    yield path, db
    db.close()


def review(db, day, cid, minutes=1.0, hour=12, type=1, ease=3, n=0):
    db.execute("INSERT INTO revlog VALUES (?, ?, ?, ?, ?)", (ms(day, hour) + n, cid, ease, int(minutes * 60000), type))
    db.commit()


@pytest.fixture
def store(tmp_path, monkeypatch, collection):
    monkeypatch.setenv("TRACKER_DB", str(tmp_path / "t.db"))
    monkeypatch.setenv("TRACKER_ANKI", str(collection[0]))
    s = Store()
    yield s
    s.close()


# --- anki ---


def test_anki_days_decks_and_types(collection):
    path, db = collection
    day = date(2026, 12, 10)
    review(db, day, 10, n=1)
    review(db, day + D, 10, hour=2, n=2)  # before 4:00: still the 10th
    review(db, day, 30, n=3)  # filtered deck, home deck is Deutsch
    review(db, day, 20, minutes=5, n=4)  # English
    review(db, day, 10, type=4, ease=0, n=5)  # rescheduled by hand
    review(db, day, 99, n=6)  # deleted card
    review(db, day - 9 * D, 99, n=7)  # deleted, before any German
    data = anki.load(path)
    assert data.error is None and data.decks[2] == "English::Words"
    minutes, cards = data.per_day([2])
    assert minutes == {day: pytest.approx(4)} and cards == {day: 4}
    assert data.per_day([1, 2, 3]) == ({}, {})


def test_anki_open_in_wal_mode_is_read_and_left_alone(collection):
    path, db = collection
    db.execute("PRAGMA locking_mode = EXCLUSIVE")
    db.execute("PRAGMA journal_mode = WAL")
    review(db, date(2026, 12, 10), 10)
    before = {p.name: p.read_bytes() for p in path.parent.iterdir()}
    data = anki.load(path)
    assert data.error is None and len(data.reviews) == 1  # only in the -wal so far
    assert {p.name: p.read_bytes() for p in path.parent.iterdir()} == before


def test_anki_missing_or_broken(tmp_path):
    assert anki.load(tmp_path / "nope").error
    (tmp_path / "bad").write_text("not a database" * 100)
    assert anki.load(tmp_path / "bad").error


# --- numbers ---


@pytest.mark.parametrize("text,value", [
    ("25", 25), ("45m", 45), ("45 min", 45), ("1h", 60), ("1h30", 90), ("1h 05m", 65), ("1.5h", 90), ("1,5h", 90), ("1:30", 90),
])
def test_minutes(text, value):
    assert parse_amount(text) == value


@pytest.mark.parametrize("text", ["", "0", "-5", "abc", "25h", "1h75", "nan", "inf"])
def test_bad_minutes(text):
    with pytest.raises(TrackerError):
        parse_amount(text)


def test_other_units_and_days():
    assert parse_amount("7,5 km", "km") == 7.5 and fmt(7.5, "km") == "7.5 km"
    assert [fmt(v) for v in (0.4, 59.6, 90, 120)] == ["<1 min", "1h", "1h 30m", "2h"]
    today = date(2026, 12, 25)
    assert parse_day("yesterday", today) == today - D
    for bad in ("2026-12-26", "tomorrow"):
        with pytest.raises(TrackerError):
            parse_day(bad, today)


def test_streaks_and_levels():
    today = date(2026, 12, 25)
    days = {today - D * i: 1 for i in (1, 2, 5, 6, 7, 8)}
    assert streaks(days, today) == (2, 4)
    assert streaks({**days, today: 1}, today) == (3, 4)
    assert streaks({}, today) == (0, 0)
    assert average({today: 100, today - D: 20, today - 2 * D: 40}, today) == 30
    assert [Scale(30, False).level(v) for v in (0, 5, 15, 30, 40, 60)] == [0, 1, 2, 3, 4, 5]
    assert [Scale(120, True).level(v) for v in (0, 10, 119, 120)] == [0, 1, 4, 5]


# --- store ---


def test_trackers(store):
    german = store.trackers()[0]
    assert [a.name for a in german.activities] == ["Anki", "Video", "Podcast"]
    tid = store.save_tracker(None, "Sport", ["Gym", "Running"], "km", "blue", 5)
    sport = store.trackers()[1]
    store.add(sport.manual[0], date(2026, 12, 1), 3)
    for change in (
        dict(name="german", activities=["Gym", "Running"], unit="km"),
        dict(name="Sport", activities=["Gym", "Running"], unit="min"),  # has entries in km
        dict(name="Sport", activities=["Running"], unit="km"),  # Gym has entries
        dict(name="Sport", activities=["gym", "Gym"], unit="km"),
        dict(name="Sport", activities=["Gym"], unit="km", anki=True),
        dict(name="", activities=["Gym"]), dict(name="X", activities=[]),
    ):
        with pytest.raises(TrackerError):
            store.save_tracker(sport, **change)
    assert store.trackers()[1] == sport  # a refused change leaves nothing half done
    store.save_tracker(sport, "Sport", ["Running", "Weights"], "km")
    sport = store.trackers()[1]
    assert [a.name for a in sport.activities] == ["Running", "Weights"]
    assert store.totals(sport.activities[1]) == {date(2026, 12, 1): 3}  # renamed, kept
    store.delete_tracker(sport)
    assert not store.last_entry() and len(store.trackers()) == 1 and tid


def test_cli(store, capsys):
    cli.run(["german", "pod", "1h", "30"])
    assert "Logged Podcast 1h 30m" in capsys.readouterr().out
    cli.run(["German", "video", "20", "-d", "yesterday"])
    cli.run(["german"])
    out = capsys.readouterr().out
    assert "1h 30m · streak 2 days" in out
    cli.run(["undo"])
    assert "Removed German Video 20 min" in capsys.readouterr().out
    cli.run([])  # not a terminal: summaries instead of the app
    cli.run(["list"])
    assert "Anki (automatic)" in capsys.readouterr().out
    for bad in (["french"], ["german", "video"], ["german", "gym", "5"], ["german", "anki", "5"], ["german", "video", "x"]):
        with pytest.raises(TrackerError):
            cli.run(bad)
    assert len(store.entries_on(Library(store).today())) == 1


# --- app ---


async def type_text(pilot, text):
    await pilot.press(*("space" if c == " " else "comma" if c == "," else c for c in text))


async def test_app_flow(store, collection):
    _, db = collection
    today = Library(store).today()
    for i in range(40):
        review(db, today - D * i, 10, minutes=10 + i % 7)
    review(db, today, 20, minutes=9, n=1)
    app = TrackerApp(Library(store))
    async with app.run_test(size=(160, 42)) as pilot:
        await pilot.pause()
        main = app.screen
        assert isinstance(main, Main)
        assert main.views[0].totals()[today] == pytest.approx(19)

        await pilot.press("d")  # leave English out
        assert isinstance(app.screen, Decks)
        await pilot.press("down", "space", "enter")
        await pilot.pause()
        assert main.views[0].totals()[today] == pytest.approx(10)

        await pilot.press("up", "a", "down")
        assert isinstance(app.screen, AddEntry)
        await type_text(pilot, "zz")
        await pilot.press("enter")
        assert isinstance(app.screen, AddEntry)  # error, still open
        await pilot.press("backspace", "backspace")
        await type_text(pilot, "1h30")
        await pilot.press("enter")
        await pilot.pause()
        assert store.last_entry().activity == "Podcast" and store.last_entry().day == today - D

        await pilot.press("c")
        assert main.filter == 0 and main.query_one(Heatmap).totals[today] == 1
        await pilot.press("f", "f", "f")
        assert main.filter is None

        await pilot.press("x", "x")
        await pilot.pause()
        assert store.last_entry() is None and app.screen is main

        await pilot.press("n")
        await type_text(pilot, "Uni")
        await pilot.press("tab")
        await type_text(pilot, "study, projects")
        await pilot.press("tab", "tab")
        await type_text(pilot, "2h")
        await pilot.press("ctrl+s")
        await pilot.pause()
        uni = store.trackers()[1]
        assert (uni.name, uni.goal, [a.name for a in uni.activities]) == ("Uni", 120, ["study", "projects"])
        assert main.tracker.name == "Uni"
        await pilot.press("tab")
        assert main.views[main.index].name == "All"
        await pilot.press("a", "shift+tab", "e")
        assert isinstance(app.screen, EditTracker)
        await pilot.click("#delete")
        await pilot.pause()
        assert isinstance(app.screen, Confirm)
        await pilot.click("#yes")
        await pilot.pause()
        await pilot.pause()
        assert app.screen is main and len(store.trackers()) == 1


async def test_app_notices_outside_changes(store, collection):
    app = TrackerApp(Library(store))
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        today = app.screen.today
        cli.run(["german", "video", "12"])
        review(collection[1], today, 10, minutes=3)
        app.screen.poll()
        assert app.screen.views[0].totals()[today] == pytest.approx(15)


async def test_open_key(store, tmp_path):
    out = tmp_path / "opened"
    script = tmp_path / "with spaces"
    script.write_text(f"#!/bin/sh\ntouch '{out}'\n")
    script.chmod(0o755)
    broken = tmp_path / "broken"
    broken.write_text("#!/bin/sh\necho 'already running' >&2\nexit 1\n")
    broken.chmod(0o755)
    app = TrackerApp(Library(store))
    async with app.run_test(size=(120, 45)) as pilot:
        await pilot.pause()
        said = lambda: [n.message for n in app._notifications]
        assert "open" not in {b.binding.action for b in app.screen.active_bindings.values() if b.enabled}
        await pilot.press("o")
        assert not said()  # nothing to open yet

        await pilot.press("e")
        app.screen.query_one("#open").value = str(script)
        await pilot.press("ctrl+s")
        await pilot.pause()
        assert store.trackers()[0].open == str(script)
        assert "open" in {b.binding.action for b in app.screen.active_bindings.values() if b.enabled}
        await pilot.press("o")
        await pilot.pause(1)
        assert out.exists()

        for target, message in ((str(broken), "already running"), (str(tmp_path / "gone"), "Couldn't open it"), ("'", "Couldn't open it")):
            t = store.trackers()[0]
            store.save_tracker(t, t.name, [a.name for a in t.manual], anki=True, open=target)
            app.screen.reload()
            await pilot.press("o")
            await pilot.pause(2.8 if target == str(broken) else 0.1)
            assert any(message in m for m in said()), said()


def test_old_database_gets_the_open_column(tmp_path):
    path = tmp_path / "old.db"
    db = sqlite3.connect(path)
    db.executescript(SCHEMA.replace(",\n  open TEXT", ""))
    db.execute("INSERT INTO trackers (name) VALUES ('Old')")
    db.commit()
    for _ in range(2):
        s = Store(path)
        assert [(t.name, t.open) for t in s.trackers()] == [("Old", None)]
        s.close()
    # The version installed before this one still works with it.
    db.execute("INSERT INTO trackers (name, unit, color, goal) VALUES ('New', 'min', 'blue', 5)")
    db.close()


@pytest.mark.parametrize("size", [(200, 50), (82, 40), (40, 20), (12, 6)])
async def test_heatmap_cursor_and_click(store, size):
    app = TrackerApp(Library(store))
    async with app.run_test(size=size) as pilot:
        await pilot.pause()
        main, heat = app.screen, app.screen.query_one(Heatmap)
        assert all(len(line) <= max(heat.size.width, 1) for line in heat.render().plain.split("\n")) or size[0] < 20
        await pilot.press("left_square_bracket", "left_square_bracket")
        assert heat.first_week <= main.day <= heat.last_week + 6 * D
        assert heat.render().plain.count("[") == 1
        await pilot.press("t", "right")
        assert main.day == main.today
        if size[0] > 60:
            await pilot.click(Heatmap, offset=(heat.LEFT + 2 * (heat.weeks - 2), 3))
            assert main.day == heat.last_week - 7 * D + 2 * D


@pytest.mark.parametrize("size", [(160, 42), (102, 29), (60, 30), (12, 6)])
async def test_all_shows_every_heatmap(store, size):
    store.save_tracker(None, "Uni", ["study"], "min", "blue", 60)
    store.save_tracker(None, "Sport", ["Running"], "km", "red")
    german, uni, sport = store.trackers()
    today = Library(store).today()
    store.add(german.manual[0], today, 20)
    store.add(uni.manual[0], today, 30)
    store.add(sport.manual[0], today, 7)
    app = TrackerApp(Library(store))
    async with app.run_test(size=size) as pilot:
        await pilot.pause()
        main = app.screen
        assert main.tracker is None and main.views[main.index].name == "All"  # what it opens on
        assert main.query_one("#overview").display and not main.query_one("#year").display
        assert [b.totals for b in main.blocks] == [{today: 20}, {today: 30}, {today: 7}]
        assert main.views[-1].totals() == {today: 50}  # kilometres aren't minutes
        day = main.query_one("#all-day").render().plain
        assert day.startswith("50 min") and "7 km" in day

        await pilot.press("left")
        assert all(b.cursor == today - 7 * D and b.render().plain.count("[") == 1 for b in main.blocks)
        if size[0] > 100:
            assert all(main.region.contains_region(b.region) for b in main.blocks)
            second = main.blocks[1]
            offset = (2 + second.LEFT + 2 * (second.weeks - 3), 2)  # inside the border: a Monday
            await pilot.click(second, offset=offset)
            assert main.day == second.last_week - 14 * D
            await pilot.click(second, offset=(20, 0))  # the border isn't a day
            assert main.day == second.last_week - 14 * D

        await pilot.press("tab")
        await pilot.pause()
        assert main.tracker.name == "German" and main.query_one("#year").display
        await pilot.press("shift+tab")
        store.delete_tracker(sport)
        main.reload()
        await pilot.pause()
        assert main.tracker is None and len(main.query("#overview Heatmap")) == 2
        store.delete_tracker(uni)  # one left: nothing to overview
        main.reload()
        await pilot.pause()
        assert main.tracker.name == "German" and not main.query_one("#overview").display


@pytest.mark.parametrize("width", [100, 101])
async def test_month_labels_fit(store, width):
    app = TrackerApp(Library(store))
    async with app.run_test(size=(width, 40)) as pilot:
        await pilot.pause()
        heat = app.screen.query_one(Heatmap)
        for day in (date(2026, 12, 28), date(2027, 1, 20)):  # January in the last column, and further in
            heat.last_week = None
            heat.show({}, Scale(1, False), "green", day, day)
            lines = heat.render().plain.split("\n")
            assert len(lines) == 8 and max(map(len, lines)) <= heat.size.width
        assert "2027" in lines[0]


async def test_no_trackers_left(store):
    store.delete_tracker(store.trackers()[0])
    app = TrackerApp(Library(store))
    async with app.run_test() as pilot:
        await pilot.press("a", "x", "f", "c", "tab", "e", "d", "left", "n")
        assert isinstance(app.screen, EditTracker)


def test_big_history_is_quick(store, collection):
    db = collection[1]
    start = date(2016, 1, 1)
    db.executemany("INSERT INTO revlog VALUES (?, 10, 3, 5000, 1)",
                   ((ms(start + D * (i // 50)) + i % 50,) for i in range(150_000)))
    db.commit()
    began = time.perf_counter()
    library = Library(store)
    library.view(store.trackers()[0]).totals()
    assert time.perf_counter() - began < 5
