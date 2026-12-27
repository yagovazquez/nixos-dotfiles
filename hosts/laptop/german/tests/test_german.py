import gzip
import json
import sqlite3
import subprocess

import pytest

from german import anki, captions, dictionary, session, usage, window, youtube
from german.app import GermanApp, Videos, Words
from german.store import Card, Store


def spoken(text, step=400):
    """Automatic captions: every word with its own time."""
    segs = [{"utf8": " " + w, "tOffsetMs": i * step} for i, w in enumerate(text.split())]
    return {"events": [{"tStartMs": 1000, "dDurationMs": len(segs) * step, "segs": segs}]}


def raw(word, pos, glosses=(), head="", forms=(), form_of=None):
    senses = [{"glosses": [g]} for g in glosses]
    if form_of:
        senses = [{"glosses": [f"form of {form_of}"], "form_of": [{"word": form_of}]}]
    return {"word": word, "pos": pos, "senses": senses, "head_templates": [{"expansion": head}],
            "forms": [{"form": f, "tags": list(t)} for f, *t in forms]}


ENTRIES = [
    raw("Schloss", "noun", ["lock", "castle"], "Schloss n (strong)", [("Schlösser", "plural")]),
    raw("Rad", "noun", ["wheel"], "Rad n (strong)", [("Räder", "plural")]),
    raw("Last", "noun", ["load"], "Last f (genitive Last)", [("Lasten", "plural")]),
    raw("See", "noun", ["lake"], "See m (mixed)"), raw("See", "noun", ["sea"], "See f (genitive See)"),
    raw("fangen", "verb", ["to catch"]), raw("fange", "verb", form_of="fangen"),
    raw("anfangen", "verb", ["to begin"], "anfangen (auxiliary haben)",
        [("fängt an", "present", "singular", "third-person"), ("fing an", "past"), ("angefangen", "participle", "past")]),
    raw("an", "prep", ["on, at"]), raw("ich", "pron", ["I"]), raw("im", "contraction", form_of="in dem"),
    raw("ja", "intj", ["yes"]), raw("Ja", "noun", ["a yes"], "Ja n (strong)"),
    raw("weiß", "adj", ["white"]), raw("weiß", "verb", form_of="wissen"), raw("wissen", "verb", ["to know"]),
]


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.setenv("GERMAN_ANKICONNECT", "http://127.0.0.1:9")  # never the real Anki
    monkeypatch.delenv("GERMAN_WINDOW", raising=False)  # never move real windows
    monkeypatch.setenv("GERMAN_ANKI", str(tmp_path / "none"))
    return tmp_path


@pytest.fixture(scope="session")
def built(tmp_path_factory):
    folder = tmp_path_factory.mktemp("dict")
    with gzip.open(folder / "d.gz", "wt") as f:
        f.writelines(json.dumps(e) + "\n" for e in ENTRIES)
    dictionary.build(folder / "d.gz", folder / "d.db")
    return folder / "d.db"


@pytest.fixture
def words(built):
    return dictionary.Dictionary(built)


def test_captions_drop_noise_and_keep_times():
    data = spoken("[musik] Hallo Leute, >> los geht's!")
    found = captions.words(data)
    assert [w.text for w in found] == ["Hallo", "Leute,", "los", "geht's!"]
    assert found[0].start == 1.4 and found[1].core == "Leute"


def test_hand_made_captions_spread_the_words():
    found = captions.words({"events": [{"tStartMs": 0, "dDurationMs": 3000, "segs": [{"utf8": "Ich bin\nhier."}]}]})
    assert [w.text for w in found] == ["Ich", "bin", "hier."]
    assert 0 == found[0].start < found[1].start < found[2].start < 3


def test_sentences():
    def split(text):
        return [" ".join(w.text for w in s) for s in captions.sentences(captions.words(spoken(text)))]

    assert split("Ja. Am 3. Mai komme ich, z.B. mit Dr. Bach. Gut?") == ["Ja.", "Am 3. Mai komme ich, z.B. mit Dr. Bach.", "Gut?"]
    data = spoken("Ja klar nein danke")
    data["events"][0]["segs"][2]["isSpeakerChange"] = 1
    assert len(captions.sentences(captions.words(data))) == 2


def test_lines_fit_and_lose_nothing():
    sentence = captions.words(spoken("Wir wollen das heute untersuchen, du mit den Interviews und ich " * 4))
    parts = captions.lines(sentence)
    assert [w for p in parts for w in p] == sentence
    assert len(parts) > 1 and all(sum(len(w.text) + 1 for w in p) <= captions.LINE + 1 for p in parts)


def test_lookup(words):
    assert words.lookup("Schlösser")[0].title == "das Schloss"
    assert {e.title for e in words.lookup("See")} == {"der See", "die See"}
    assert words.lookup("Lastenrad")[0].title == "das Lastenrad"
    assert words.lookup("Lastenrad")[0].forms == "Lastenräder"
    assert words.lookup("weiß")[0].word == "wissen"
    assert words.lookup("Ja", first=True)[0].pos == "intj"
    assert words.lookup("im")[0].pos == "contraction"
    assert words.lookup("anfangen")[0].forms == "fängt an, fing an, hat angefangen"
    assert words.lookup("2023") == [] == words.lookup("Xyzzy")


def test_separable_verbs(words):
    (sentence, found), = session.analyse(spoken("Ich fange heute an."), words)
    assert found[1][0].word == found[3][0].word == "anfangen"
    (_, found), = session.analyse(spoken("Ich fange an Schlösser"), words)
    assert found[1][0].word == "fangen"


def test_new_words(words, monkeypatch):
    monkeypatch.setattr(session, "BASIC", 9)
    analysed = session.analyse(spoken("Ich fange heute an. Das Schloss im Schloss."), words)
    found, share = session.new_words(analysed, {}, set(), set())
    assert {w.entry.word: w.count for w in found} == {"anfangen": 1, "Schloss": 1}
    assert 0 < share < 1
    found, _ = session.new_words(analysed, {"schloss": "deck"}, {"anfangen"}, set())
    assert found == []


def test_words_in_a_card():
    assert list(anki.words_in("die Suche / Suchaktion")) == ["suche", "suchaktion"]
    assert list(anki.words_in("<b>sich freuen</b> (über)")) == ["freuen"]
    assert list(anki.words_in("alles hängt zusammen")) == []


def test_studied_reads_only_german_decks(tmp_path):
    path = tmp_path / "collection.anki2"
    with sqlite3.connect(path) as db:
        db.executescript("""
            CREATE TABLE decks (id, name); CREATE TABLE notes (id, flds);
            CREATE TABLE cards (id, nid, did, odid, ivl, queue);
            INSERT INTO decks VALUES (1, 'Refold DE1K'), (2, 'English'), (3, 'Casual german');
            INSERT INTO cards VALUES (1, 1, 1, 0, 30, 2), (2, 2, 1, 0, 0, 0), (3, 3, 2, 0, 90, 2), (4, 4, 3, 0, 5, 2);
        """)
        db.executemany("INSERT INTO notes VALUES (?, ?)", [
            (1, "1\x1fhaben"), (2, "2\x1fzug"), (3, "along\x1fx"), (4, "die Höhle\x1fcave")])
    before = path.read_bytes()
    assert anki.studied(path) == {"haben": "known", "zug": "deck", "höhle": "deck"}
    assert path.read_bytes() == before


def test_sync_waits_for_anki_and_survives_duplicates(monkeypatch):
    store = Store()
    for word in ("Schloss", "Rad"):
        (store.clips / f"{word}.mp3").write_bytes(b"x")
        store.add_card(Card(word, f"das {word}", "", "m", "s", "v", f"{word}.mp3"))
    with pytest.raises(anki.AnkiClosed):
        anki.sync(store)
    assert len(store.waiting()) == 2 and store.saved() == {"schloss", "rad"}
    calls = []

    def request(action, **params):
        calls.append((action, params))
        if action == "addNote" and params["note"]["fields"]["Word"] == "Rad":
            raise anki.GermanError("Anki said: cannot create note because it is a duplicate")
        if action == "storeMediaFile":
            return params["filename"].lower()
        return {"deckNames": ["Refold DE1K"], "modelNames": [], "getDeckConfig": {"new": {"perDay": 20}}}.get(action, 1)

    monkeypatch.setattr(anki, "request", request)
    assert anki.sync(store) == 2
    assert not store.waiting() and not list(store.clips.iterdir())
    assert {p["note"]["deckName"] for a, p in calls if a == "addNote"} == {anki.DECK}
    assert [p["note"]["fields"]["Audio"] for a, p in calls if a == "addNote"] == ["[sound:schloss.mp3]", "[sound:rad.mp3]"]
    assert [p["decks"] for a, p in calls if a == "setDeckConfigId"] == [[anki.DECK]]
    assert anki.sync(store) == 0


def test_links():
    for link in ("https://www.youtube.com/watch?v=sw1QmNncWz4&t=3", "https://youtu.be/sw1QmNncWz4", "sw1QmNncWz4"):
        assert youtube.video_id(link) == "sw1QmNncWz4"
    assert youtube.video_id("https://example.com") is None


def test_old_downloads_are_tidied():
    import os

    for i in range(6):
        video = youtube.Video(str(i), "")
        video.folder.mkdir(parents=True)
        video.file.touch()
        os.utime(video.folder, (i, i))
    youtube.tidy(youtube.Video("0", ""))
    assert sorted(f.name for f in youtube.cache().iterdir()) == ["0", "3", "4", "5"]


def test_card_from_the_player(words):
    video = youtube.Video("sw1QmNncWz4", "Ein <Schloss>", 5)
    video.folder.mkdir(parents=True)
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=duration=5", str(video.file)], check=True)
    analysed = session.analyse(spoken("Ich weiß, das Schloss."), words)
    file = session.write(video, analysed, {}, set(), set())
    data = json.loads(file.read_text())
    entry = data["sentences"][0]["words"][3]["entries"][0]
    store = Store()
    session.make_card(store, file, 0, 3, entry, 1)
    card, = store.waiting()
    assert (card.title, card.forms, card.meaning) == ("das Schloss", "Schlösser", "castle")
    assert card.sentence == "Ich weiß, das <b>Schloss.</b>" and "&lt;Schloss&gt;" in card.source
    assert (store.clips / card.clip).stat().st_size > 1000
    assert store.remove_card("Schloss") and not store.saved() and not list(store.clips.iterdir())


async def test_app(built, monkeypatch):
    dictionary.path().write_bytes(built.read_bytes())
    video, played = youtube.Video("sw1QmNncWz4", "München", 600), []
    monkeypatch.setattr(session, "BASIC", 9)
    monkeypatch.setattr(youtube, "latest", lambda: [video])
    monkeypatch.setattr(youtube, "captions", lambda v: spoken("Ich fange heute an. Das Schloss."))
    monkeypatch.setattr(youtube.Download, "run", lambda job: video.folder.mkdir(parents=True, exist_ok=True))
    monkeypatch.setattr(session, "play", played.append)
    app = GermanApp()

    async def settle(pilot):
        for _ in range(3):
            await app.workers.wait_for_complete()
            await pilot.pause()

    async with app.run_test(size=(120, 35)) as pilot:
        await settle(pilot)
        assert isinstance(app.screen, Videos)
        await pilot.press("enter")
        await settle(pilot)
        assert isinstance(app.screen, Words) and set(app.screen.words) == {"anfangen", "Schloss"}
        first = app.screen.current()
        await pilot.press("k")
        await settle(pilot)
        assert first not in app.screen.words and first.casefold() in Store().known()
        await pilot.press("u")
        await settle(pilot)
        assert first in app.screen.words
        await pilot.press("enter")
        await settle(pilot)
        assert len(played) == 1
        await pilot.press("escape")
        await settle(pilot)
        assert isinstance(app.screen, Videos)


async def test_first_launch_installs_the_dictionary(tmp_path, monkeypatch):
    """Inside the app on purpose: Textual replaces stderr, which breaks starting processes."""
    source = tmp_path / "source.gz"
    with gzip.open(source, "wt") as f:
        f.writelines(json.dumps(e) + "\n" for e in ENTRIES)
    monkeypatch.setattr(dictionary, "URL", source.as_uri())
    monkeypatch.setattr(youtube, "latest", lambda: [])
    app = GermanApp()
    async with app.run_test() as pilot:
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert isinstance(app.screen, Videos)
    assert dictionary.Dictionary().lookup("Schloss")
    assert [f.name for f in dictionary.path().parent.glob("dictionary*")] == ["dictionary.db"]


def fake_ytdlp(tmp_path, monkeypatch, script):
    program = tmp_path / "bin" / "yt-dlp"
    program.parent.mkdir()
    program.write_text(f"#!/bin/sh\ncd {tmp_path}\necho x >> tries\nn=$(wc -l < tries)\n{script}\n")
    program.chmod(0o755)
    monkeypatch.setenv("PATH", str(program.parent), prepend=":")
    monkeypatch.setattr(youtube.Download, "PAUSE", 0)
    return lambda: len((tmp_path / "tries").read_text().split())


def test_an_interrupted_download_tries_again(tmp_path, monkeypatch):
    video, news = youtube.Video("sw1QmNncWz4", ""), []
    tries = fake_ytdlp(tmp_path, monkeypatch, f"""
        echo 10000000/20000000/1000000
        [ $n = 1 ] && {{ echo "ERROR: unable to download video data: HTTP Error 403: Forbidden"; exit 1; }}
        touch {video.file}""")
    assert youtube.Download(video, lambda *n: news.append(n)).run() == video.file
    assert tries() == 2 and news[0] == (0.5, "10 of 20 MB · 10 s left") and "trying again" in news[1][1]


def test_a_silent_download_is_not_waited_for_forever(tmp_path, monkeypatch):
    tries = fake_ytdlp(tmp_path, monkeypatch, "exec sleep 30")
    monkeypatch.setattr(youtube.Download, "SILENCE", 0.2)
    with pytest.raises(anki.GermanError, match="stopped sending"):
        youtube.Download(youtube.Video("sw1QmNncWz4", "")).run()
    assert tries() == 3


async def test_a_failed_download_stays_on_screen_and_can_be_retried(built, monkeypatch):
    dictionary.path().write_bytes(built.read_bytes())
    results = [anki.GermanError("YouTube said no."), None]

    def run(job):
        if error := results.pop(0):
            raise error

    monkeypatch.setattr(youtube, "captions", lambda v: spoken("Das Schloss."))
    monkeypatch.setattr(youtube.Download, "run", run)
    app = GermanApp(youtube.Video("sw1QmNncWz4", "x"))
    async with app.run_test(size=(120, 35)) as pilot:
        for expected in ("YouTube said no. Press r", "ready"):
            for _ in range(3):
                await app.workers.wait_for_complete()
                await pilot.pause()
            assert expected in str(app.screen.query_one("#download").render())
            await pilot.press("r")
    assert not results


def test_the_window_hides_and_always_comes_back(monkeypatch):
    calls, here = [], '{"id": 3, "name": "3"}'

    def hyprctl(*args):
        calls.append(args[-1])
        return here if args[0] == "activeworkspace" else ""

    monkeypatch.setattr(window, "_hyprctl", hyprctl)
    with window.hidden():
        pass
    assert calls == []  # `german` typed in a terminal: leave it alone
    monkeypatch.setenv("GERMAN_WINDOW", "1")
    with pytest.raises(anki.GermanError), window.hidden():
        assert "special:german" in calls[0] and "follow = false" in calls[0]
        raise anki.GermanError("the player failed")
    assert "workspace = '3', follow = true" in calls[2] and "focus" in calls[3]
    here = ""
    with window.hidden():
        pass
    assert "workspace = '1'" in calls[-2]


def test_time_goes_to_the_tracker(tmp_path, monkeypatch):
    import time

    program = tmp_path / "bin" / "tracker"
    program.parent.mkdir()
    program.write_text(f'#!/bin/sh\n[ -e {tmp_path}/broken ] && {{ echo "No tracker" >&2; exit 1; }}\necho "$@" >> {tmp_path}/log\n')
    program.chmod(0o755)
    monkeypatch.setenv("PATH", str(program.parent), prepend=":")

    def spend(seconds, ago=0):
        usage.path().write_text(json.dumps({"seconds": seconds, "at": time.time() - ago}))
        return usage.log()

    assert usage.log() == "" and spend(20) == "" and not usage.path().exists()
    (tmp_path / "broken").touch()
    with pytest.raises(anki.GermanError, match="No tracker"):
        spend(750)
    (tmp_path / "broken").unlink()
    assert usage.log() == "12 min logged in tracker." and usage.log() == ""  # kept, then logged once
    spend(600, ago=2 * 86400)
    now, old = (tmp_path / "log").read_text().splitlines()
    assert now == "german video 12.5" and old.startswith("german video 10.0 -d 20")
