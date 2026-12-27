import bz2
import json
import random
from datetime import date

import pytest
from test_german import home, raw  # noqa: F401  (home is a fixture)

from german import dictionary, sentences, usage
from german.game import Game
from german.luecken import Ask, Home, LueckenApp, Question, Result
from german.sentences import Sentences
from german.store import Store

NOUNS = [("Hund", "m", "dog", "Hunde"), ("Tisch", "m", "table", "Tische"), ("Baum", "m", "tree", "Bäume"), ("Brief", "m", "letter", "Briefe"),
         ("Katze", "f", "cat", "Katzen"), ("Kater", "m", "tomcat, cat", "Kater")]
WORDS = [raw(w, "noun", [m], f"{w} {g} (x)", [(p, "plural")]) for w, g, m, p in NOUNS]
WORDS += [raw("ich", "pron", ["I"]), raw("mich", "pron", ["me"]), raw("sehen", "verb", ["to see"], "sehen (x)", [("sehe", "present")]),
          raw("den", "article", ["the"]), raw("der", "article", ["the"]), raw("heute", "adv", ["today"]), raw("sein", "verb", ["to be"], "sein (x)", [("ist", "present")]),
          raw("hier", "adv", ["here"]), raw("groß", "adj", ["big"]), raw("er", "pron", ["he"])]
GERMAN = [
    (1, "Ich sehe heute den Hund.", "anna"), (2, "Der Tisch ist heute hier.", "anna"), (3, "Ich sehe den Baum heute.", "anna"),
    (4, "Der Brief ist heute hier.", "anna"), (5, "Ich sehe den Kater heute.", "anna"), (6, "Er sehe mich heute hier.", "anna"),
    (7, "Der Hund ist heute hier.", "bob"),  # not a native speaker
    (8, "Der Hund ist hier, daß.", "anna"), (9, "Tom sehe den Hund heute.", "anna"), (10, "Hund hier.", "anna"),
    (11, "Der Hund ist heute groß.", "anna"),  # not translated
]
ENGLISH = {1: "I see the dog today.", 2: "The table is here today.", 3: "I see the tree today.", 4: "The letter is here today.",
           5: "I see the cat today.", 6: "He sees me here today.", 7: "x", 8: "x", 9: "x", 10: "x"}


@pytest.fixture(scope="session")
def files(tmp_path_factory):
    import gzip

    folder = tmp_path_factory.mktemp("tatoeba")
    with gzip.open(folder / "d.gz", "wt") as f:
        f.writelines(json.dumps(e) + "\n" for e in WORDS)
    dictionary.build(folder / "d.gz", folder / "d.db")
    content = {
        "users": "deu\t5\tanna\tI like\nwriting\ndeu\t2\tbob\t\n",
        "german": "".join(f"{i}\tdeu\t{t}\t{u}\t\\N\t\\N\n" for i, t, u in GERMAN),
        "links": "".join(f"{i}\t{100 + i}\n" for i in ENGLISH), "english": "".join(f"{100 + i}\teng\t{t}\n" for i, t in ENGLISH.items()),
    }
    result = {}
    for name, text in content.items():
        result[name] = folder / f"{name}.bz2"
        result[name].write_bytes(bz2.compress(text.encode()))
    sentences.build(result, folder / "s.db", dictionary=dictionary.Dictionary(folder / "d.db"))
    return folder


def test_only_good_sentences_are_kept(files):
    kept = Sentences(files / "s.db").db.execute("SELECT id FROM sentence ORDER BY id").fetchall()
    assert [i for i, in kept] == [1, 2, 3, 4, 5, 6]


def test_word_questions(files):
    s = Sentences(files / "s.db", random.Random(1))
    assert s.words(["hund", "nothing", "baum"]) == ["Hund", "Baum"]
    task = s.word_task("Hund", 0)
    assert task.gap == "Ich sehe heute den _____." and task.answer == "Hund" and task.english == "I see the dog today."
    assert set(task.options) <= {"Hund", "Tisch", "Baum", "Brief", "Kater"} and "Hund" in task.options and len(task.options) == 4
    assert s.word_task("Haus", 0) is None


def test_grammar_questions(files):
    s = Sentences(files / "s.db", random.Random(1))
    tasks = {t.text: t for t in map(s.grammar_task, s.grammar(50))}
    assert tasks["Ich sehe heute den Hund."].answer == "den"
    start = tasks["Der Tisch ist heute hier."]
    assert start.answer == "Der" and all(o[0] == "D" for o in start.options) and start.gap.startswith("_____ Tisch")
    assert sorted(tasks["Er sehe mich heute hier."].options) == ["ich", "mich", "mir"]


@pytest.mark.parametrize("article, noun, gender, plural, form, expected", [
    ("den", "Hund", "m", "Hunde", "Hund", "der Hund, Akkusativ"), ("Dem", "Hund", "m", "Hunde", "Hund", "der Hund, Dativ"),
    ("der", "Katze", "f", "Katzen", "Katze", "die Katze, Dativ/Genitiv"), ("die", "Hund", "m", "Hunde", "Hunde", "der Hund, Plural"),
    ("ihr", "Auto", "n", "Autos", "Auto", "das Auto, Nominativ/Akkusativ"), ("des", "Hund", "m", "Hunde", "Hundes", "der Hund, Genitiv"),
    ("den", "Hund", "m", "Hunde", "Hunden", "der Hund, Plural"), ("mich", "Hund", "m", "Hunde", "Hund", ""),
])
def test_why_an_article_is_right(article, noun, gender, plural, form, expected):
    assert sentences.explain(article, dictionary.Entry(noun, "noun", gender, plural), form) == expected


def test_the_shared_rules_work_with_questions(files):
    s = Sentences(files / "s.db", random.Random(1))
    game = Game([Question("w:Hund"), Question("w:Baum")], {}, date(2026, 12, 27), quick=10)
    question = game.next()
    question.task = s.word_task(question.word[2:], 0)
    assert game.answer(question.answer, 8) and game.progress[question.word].box == 2


async def test_playing(files, monkeypatch):
    dictionary.path().write_bytes((files / "d.db").read_bytes())
    sentences.path().write_bytes((files / "s.db").read_bytes())
    monkeypatch.setattr("german.luecken.ROUND", 3)
    monkeypatch.setattr(usage, "add", lambda seconds, activity: None)
    app = LueckenApp()
    async with app.run_test(size=(100, 30)) as pilot:
        while not app.ready:
            await pilot.pause(0.05)
        await pilot.pause()
        await pilot.press("4")
        await pilot.pause()
        ask = app.screen
        assert isinstance(ask, Ask)
        for turn in range(3):
            task = ask.game.current.task
            assert "_____" in task.gap and ask.answered is None
            at = task.options.index(task.answer)
            await pilot.press("space")  # nothing before answering
            await pilot.press(str(at + 1 if turn else (at + 1) % len(task.options) + 1))
            await pilot.pause()
            assert ask.answered and ask.cursor == task.at
            await pilot.press("enter")
            await pilot.pause()
        assert isinstance(app.screen, Result) and ask.game.correct == 2 and len(ask.game.missed) == 1
        await pilot.press("enter")
        await pilot.pause()
        assert isinstance(app.screen, Ask)
        await pilot.press("escape")
        await pilot.pause()
        assert isinstance(app.screen, Home)
    assert len(Store().clozes()) == 3
