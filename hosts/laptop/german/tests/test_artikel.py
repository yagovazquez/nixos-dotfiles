import json
import random
from datetime import date, timedelta

import pytest
from test_german import ENTRIES, built, home, raw  # noqa: F401  (home and built are fixtures)

from german import artikel, dictionary, nouns, usage
from german.artikel import ArtikelApp, Home, Play, Result, Rules
from german.game import HIDDEN, Game, Progress
from german.nouns import Noun, Reasons
from german.store import Store

TODAY = date(2026, 12, 27)
WORDS = [Noun(w, g, "", "") for w, g in (("Tisch", "m"), ("Lampe", "f"), ("Buch", "n"), ("Baum", "m"), ("Tür", "f"))]
WRONG = {"m": "f", "f": "n", "n": "m"}


def game(progress=None, words=WORDS, today=TODAY):
    return Game(words, {} if progress is None else progress, today, rng=random.Random(1))


def test_a_miss_returns_in_the_round_and_tomorrow():
    progress, g = {}, None
    g = game(progress, [Noun(f"Wort{chr(97 + i)}", "m", "", "") for i in range(26)])
    missed = g.next()
    assert not g.answer("f", 1) and progress[missed.word].box == 0
    order = []
    for _ in range(20):
        order.append(g.next().word)
        g.answer("m", 1)
    assert [i for i, w in enumerate(order) if w == missed.word] == [3, 13]  # after 4 and 10 more
    assert progress[missed.word].due == (TODAY + timedelta(days=1)).isoformat()
    assert g.answers == 19 and g.correct == 18


def test_boxes_grow_only_when_due_and_quick():
    progress = {"Tisch": Progress(3, TODAY.isoformat(), 5, 0), "Lampe": Progress(3, TODAY.isoformat(), 5, 0),
                "Buch": Progress(3, "2027-01-20", 5, 0)}
    g = game(progress, WORDS[:3])
    for seconds in (1, 30):
        noun = g.next()
        assert noun.word != "Buch"
        g.answer(noun.gender, seconds)
        assert progress[noun.word].box == (4 if seconds == 1 else 3)
        assert progress[noun.word].due > TODAY.isoformat()
    noun = g.next()  # nothing left: extra practice changes no dates
    before = progress[noun.word].due
    g.answer(noun.gender, 1)
    assert progress[noun.word].due == before


def test_new_words_need_a_quick_answer_to_skip_a_day():
    progress, g = {}, None
    g = game(progress)
    for seconds, box in ((1, 2), (5, 1)):
        noun = g.next()
        g.answer(noun.gender, seconds)
        assert progress[noun.word].box == box


def test_no_new_words_after_many_misses():
    many = [Noun(f"W{chr(97 + i // 26)}{chr(97 + i % 26)}", "m", "", "") for i in range(80)]
    g = game({}, many)
    for _ in range(60):
        g.answer("m" if g.next().word in g.first else "f", 1)
    assert len(g.missed) == g.answers == 10


def test_hidden_words_never_return():
    progress, g = {}, None
    g = game(progress)
    word = g.next().word
    g.answer(WRONG[g.current.gender], 1)
    g.hide()
    assert progress[word].box == HIDDEN
    assert word not in [g.next().word for _ in range(1)] and not g.again
    g = game(progress)
    for _ in range(40):
        assert g.next().word != word
        g.answer(g.current.gender, 1)


def test_reasons():
    words = [Noun(w, "f", "", "") for w in ("Meinung", "Wohnung", "Zeitung", "Rechnung", "Heizung", "Übung", "Tür")]
    words += [Noun("Sprung", "m", "", ""), Noun("Haus", "n", "", ""), Noun("Freund", "m", "", "")]
    r = Reasons(words)
    assert r.why(words[0]) == "-ung is 86% die"
    assert r.why(Noun("Sprung", "m", "", "")) == "An exception! -ung is usually die"
    assert r.why(Noun("Haustür", "f", "", "")) == "The last part decides: die Tür"
    assert r.why(Noun("Freundin", "f", "", "")) == "-in makes the female form of der Freund"
    assert r.why(Noun("Haus", "n", "", "")) == ""
    assert [x.title for x in r.table()[0].exceptions] == ["der Sprung"]


def test_the_noun_list(tmp_path, monkeypatch):
    import gzip

    entries = ENTRIES + [
        raw("Tag", "noun", ["day"], "Tag m (strong)", [("Tage", "plural")]),
        raw("Tage", "noun", ["old word"], "Tage m (x)"), raw("Aber", "noun", ["but"], "Aber n (x)", [("Aber", "plural")]),
        raw("aber", "conj", ["but"]), raw("Frage", "noun", ["question"], "Frage f (x)", [("Fragen", "plural")]),
        raw("frage", "verb", form_of="fragen"), raw("Habe", "noun", ["belongings"], "Habe f (x)"),
        raw("habe", "verb", form_of="haben"), raw("Kunde", "noun", ["customer, client"], "Kunde m (weak)"),
        raw("Kunde", "noun", ["tidings"], "Kunde f (x)"),
    ]
    with gzip.open(tmp_path / "d.gz", "wt") as f:
        f.writelines(json.dumps(e) + "\n" for e in entries)
    db = tmp_path / "d.db"
    dictionary.build(tmp_path / "d.gz", db)
    monkeypatch.setattr(nouns, "COMMON", 0)
    found = {n.word: n for n in nouns.common(db)}
    assert {"Schloss", "Tag", "Frage", "Rad"} <= set(found)
    assert not {"See", "Kunde", "Tage", "Aber", "Habe", "Ja"} & set(found)
    assert nouns.common(db) == list(found.values())  # remembered
    cards = [("kunde", "Noun: customer"), ("frage", "Verb: to ask"), ("tag", ""), ("see", "Noun: something")]
    assert [n.title for n in nouns.from_decks(cards, db)] == ["der Kunde", "der Tag"]


async def test_playing(built, monkeypatch):  # noqa: F811
    dictionary.path().write_bytes(built.read_bytes())
    monkeypatch.setattr(nouns, "common", lambda: WORDS)
    logged = []
    monkeypatch.setattr(usage, "add", lambda seconds, activity: logged.append(activity))
    keys = {"f": "left", "n": "down", "m": "right"}
    app = ArtikelApp()
    async with app.run_test(size=(76, 22)) as pilot:
        await app.workers.wait_for_complete()
        await pilot.press("r")
        assert isinstance(app.screen, Rules)
        await pilot.press("escape", "enter")
        play = app.screen
        assert isinstance(play, Play)
        noun = play.game.current
        await pilot.press(keys[WRONG[noun.gender]], keys[WRONG[noun.gender]])
        assert play.correcting and play.game.current == noun  # waits for the right one
        await pilot.press(keys[noun.gender])
        assert not play.correcting and play.game.answers == 1
        await pilot.press("space", "left")
        assert play.game.answers == 1  # paused
        await pilot.press("space", keys[play.game.current.gender])
        assert play.game.score == 10
        play.left = 0
        await pilot.pause(0.3)
        assert isinstance(app.screen, Result) and app.screen.record and logged == ["genders"]
        await pilot.press("escape")
        assert isinstance(app.screen, Home)
    store = Store()
    assert store.best_score() == 10 and len(store.nouns()) == 2 and store.nouns()[noun.word][3] == 1
