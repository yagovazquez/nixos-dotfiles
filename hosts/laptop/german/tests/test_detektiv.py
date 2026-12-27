import json
import random

import pytest
from test_german import built, home  # noqa: F401  (fixtures)

from german import dictionary, usage
from german.case import PICKS, Play, cases, parse
from german.detektiv import DetektivApp, Home, Notebook, Story, load_progress
from german.look import find, look
from german.paths import GermanError
from german.store import Store

ALL = cases()
every_case = pytest.mark.parametrize("case", ALL, ids=lambda c: c.id)


def go(play, to):
    play.choose(next(c for c in play.choices() if c.to == to))


def finish(play, rng):
    """Plays at random until the accusation, with every link found."""
    for step in range(400):
        if play.state.accusing:
            return
        choices = play.choices()
        assert choices or not play.scene.choices or not play.left, play.scene.id  # never stuck
        play.choose(rng.choice(choices)) if choices else play.forward()
        for pair in play.case.links:
            if pair <= set(play.state.clues):
                play.combine(*pair)
    raise AssertionError("it never ends")


@every_case
def test_everything_exists_and_is_used(case):
    targets = {c.to for s in case.scenes.values() for c in s.choices} | {x for p in case.parts for x in (p.first, p.last)}
    endings = {"ende-gut", "ende-knapp", "ende-schwach", "wahrheit"}
    endings |= {f"ende-{p}" for p in case.people if p != case.info["culprit"]}
    assert case.info["culprit"] in case.people
    assert targets | endings == set(case.scenes)
    given = {c for s in case.scenes.values() for c in s.clues} | {c for c, _ in case.links.values()}
    assert given == set(case.clues)
    asked = {x for s in case.scenes.values() for c in s.choices for x in c.needs + c.unless}
    assert asked | case.evidence | {c for pair in case.links for c in pair} <= set(case.clues)
    assert all(s.text for s in case.scenes.values()) and all(c.text for c in case.clues.values())
    assert all(text for _, text in case.links.values())
    assert all(c.english for s in case.scenes.values() for c in s.choices) and case.info["english"]
    assert all(p.text and p.end > p.start for p in case.parts)


@every_case
def test_random_games_end_and_can_be_won(case):
    won = 0
    for seed in range(300):
        play = Play(case)
        finish(play, random.Random(seed))
        good = list(set(play.state.clues) & case.evidence)[:PICKS]
        play.accuse(case.info["culprit"], good)
        won += play.solved
    assert won > 200  # even without any plan


@every_case
def test_time_is_short_but_the_last_part_is_enough(case):
    play = Play(case)
    costs = sum(c.minutes for s in case.scenes.values() for c in s.choices if c.to in case.scenes)
    assert costs > sum(p.end - p.start for p in case.parts)
    while play.state.part < len(case.parts) - 1:  # waste everything before
        play.state.minutes = play.part.end
        play.forward()
    won = False
    for seed in range(300):
        late = Play(case, play.saved() | {"clues": list(play.state.clues), "seen": list(play.state.seen)})
        finish(late, random.Random(seed))
        won |= len(set(late.state.clues) & case.evidence) >= PICKS
    assert won


def test_the_first_case():
    play = Play(ALL[0])
    go(play, "haus")
    go(play, "anlage")
    assert play.fresh == ["protokoll", "uhr"] and play.left == 120
    play.forward()
    assert play.scene.id == "haus" and play.text.startswith("Du stehst wieder")
    assert "anlage" not in [c.to for c in play.choices()]  # seen
    assert play.hint() == "protokoll"
    assert play.combine("uhr", "protokoll")[0] == "echte-zeit"
    assert play.combine("uhr", "protokoll")[0] is None and play.hint() is None
    play = Play(ALL[0], json.loads(json.dumps(play.saved())))  # as it's saved
    assert play.scene.id == "haus" and "echte-zeit" in play.state.clues
    play.state.minutes = play.part.end - 5
    go(play, "lindner")
    assert play.scene.id == "lindner" and not play.choices()  # read it, but the time is up
    play.forward()
    assert play.scene.id == "ende-vormittag"
    play.forward()
    assert play.scene.id == "stadt" and play.left == 120


def test_accusing():
    play = Play(ALL[0])
    play.accuse("jonas", ["umschlag", "skizzen", "zittern"])
    assert play.scene.id == "ende-jonas" and not play.solved
    play.think_again()
    assert play.state.accusing
    for clues, ending in ((["umschlag", "uhr", "echte-zeit"], "ende-schwach"), (["uhr", "vertrag", "echte-zeit"], "ende-knapp"),
                          (["nasse-hose", "vertrag", "echte-zeit"], "ende-gut")):
        play.accuse("vogt", clues)
        assert play.scene.id == ending
    play.tell_truth()
    assert play.scene.id == "wahrheit" and play.solved


def test_looking_a_word_up(built):  # noqa: F811
    d = dictionary.Dictionary(built)
    for typed in ("Schloss", "schloss", "das Schloss", " SCHLOSS "):
        assert find(d, typed)[0][0].word == "Schloss", typed
    dictionary.path().write_bytes(built.read_bytes())
    assert "das" in look("schloss") and "1. " in look("schloss")
    nothing = look("Schlos")
    assert "isn't in the dictionary" in nothing and "Schloss" in nothing
    with pytest.raises(GermanError):
        look(" ")


def test_mistakes_in_a_case_say_where():
    with pytest.raises(GermanError, match="line 4"):
        parse("title: x\n% A | 9:00 | 10:00 | a | b\n= a: A\n- ten Go > b\n")


async def test_playing(built, monkeypatch):  # noqa: F811
    dictionary.path().write_bytes(built.read_bytes())
    logged = []
    monkeypatch.setattr(usage, "add", lambda seconds, activity: logged.append(activity))
    app = DetektivApp()
    async with app.run_test(size=(110, 34)) as pilot:
        while not app.dictionary:
            await pilot.pause(0.05)
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause()
        assert isinstance(app.screen, Story)
        await pilot.press("1", "1")  # into the house, up to the studio
        await pilot.pause()
        assert app.play.scene.id == "atelier"
        story = app.screen
        at = next(i for i, w in enumerate(story.words) if w[3])
        story.action_word(at)
        word = story.entry().word
        assert app.play.state.shown  # hard words were explained
        await pilot.press("s")
        assert [c.word for c in Store().waiting()] == [word] and "<b>" in Store().waiting()[0].sentence
        await pilot.press("s")
        assert not Store().waiting()  # undone
        await pilot.press("n")
        await pilot.pause()
        assert isinstance(app.screen, Notebook)
        await pilot.press("t", "escape", "g", "escape", "escape")
        await pilot.pause()
        assert isinstance(app.screen, Home) and app.play is None
        assert load_progress()[ALL[0].id]["scene"] == "atelier"
        app.spent = 5
    assert logged == ["detective"]
