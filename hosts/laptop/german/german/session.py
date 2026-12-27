"""Prepares a video for the player, and turns what you pick into cards."""

import html
import json
import math
import os
import shutil
import subprocess
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from . import captions as cc
from .dictionary import SMALL, Entry, _frequency
from .paths import GermanError, cache
from .store import Card, key
from .usage import path as time_file

PARTICLES = set(
    "ab an auf aus bei dar ein empor entgegen fest fort frei gegenüber her heraus herein herum hervor hin hinaus hinein"
    " hinzu klar los mit nach nieder raus rein rum statt teil um unter vor voran voraus vorbei weg weiter wieder zu"
    " zurück zusammen".split()
)
BASIC = 4.75  # Zipf frequency; Refold leaves out words this common (Haus, Tag, geben)
LONGEST_CLIP = 12  # seconds; longer sentences only keep the line you were on
SHOWN = 92  # characters of a meaning


def color(slot, default):
    # NIX_THEME_*: exported by home/theme.nix from the stylix palette.
    return os.environ.get(f"NIX_THEME_{slot}") or default


COLORS = {
    "bg": color("BASE00", "#16161e"), "raised": color("BASE01", "#292e42"), "selected": color("BASE02", "#263152"),
    "dim": color("BASE04", "#a9b1d6"), "fg": color("BASE05", "#c0caf5"), "red": color("BASE08", "#f7768e"),
    "orange": color("BASE09", "#ff9e64"), "yellow": color("BASE0A", "#e0af68"), "green": color("BASE0B", "#9ece6a"),
    "cyan": color("BASE0C", "#7dcfff"), "blue": color("BASE0D", "#7aa2f7"), "purple": color("BASE0E", "#bb9af7"),
}


@dataclass
class NewWord:
    entry: Entry
    count: int
    sentence: str

    @property
    def usefulness(self):
        return _frequency(self.entry.word) + math.log2(self.count)


def analyse(captions, dictionary):
    """[(sentence, [entries of each word])] for the whole video."""
    return look_up(cc.sentences(cc.words(captions)), dictionary)


def look_up(sentences, dictionary):
    result = []
    for sentence in sentences:
        found = [list(dictionary.lookup(w.core, i == 0)) for i, w in enumerate(sentence)]
        for i, word in enumerate(sentence):
            particle = word.core.lower()
            # "Ich fange heute an." The particle closes its clause.
            if particle not in PARTICLES or not (word.text[-1] in ",.;:?!" or i == len(sentence) - 1):
                continue
            for j in range(i - 1, -1, -1):
                if sentence[j].text[-1] in ",.;:":
                    break
                verb = next((e for e in found[j][:2] if e.pos == "verb"), None)
                if verb and (whole := dictionary.separable(verb.word, particle)):
                    found[i] = whole + found[i]
                    found[j] = whole + found[j]
                    break
        result.append((sentence, found))
    return result


def status(entries, studied, known, saved):
    """What you already know about a word, judged by its likeliest meaning."""
    if not entries:
        return ""
    entry, word = entries[0], key(entries[0].word)
    if word in saved:
        return "saved"
    if word in known or studied.get(word) == "known":
        return "known"
    if word in studied:
        return "deck"
    basic = entry.pos in SMALL or entry.pos in ("name", "intj") or _frequency(entry.word) >= BASIC
    return "known" if basic else "new"


def new_words(analysed, studied, known, saved):
    """(words you probably don't know, most useful first; share of the speech you know)"""
    count, first, kinds = Counter(), {}, Counter()
    for sentence, found in analysed:
        here = set()  # both halves of "fange ... an" are one word
        for entries in found:
            kind = status(entries, studied, known, saved)
            kinds[kind] += 1
            if kind == "new":
                word = key(entries[0].word)
                count[word] += word not in here
                here.add(word)
                first.setdefault(word, (entries[0], " ".join(w.text for w in sentence)))
    words = [NewWord(entry, count[word], text) for word, (entry, text) in first.items()]
    total = sum(n for kind, n in kinds.items() if kind)
    return sorted(words, key=lambda w: w.usefulness, reverse=True), 1 - kinds["new"] / total if total else 0


def _shorten(text):
    return text if len(text) <= SHOWN else text[: SHOWN - 1].rstrip() + "…"


def write(video, analysed, studied, known, saved):
    """Everything the player needs, looked up in advance."""
    entries, numbers, lines, sentences, states = [], {}, [], [], {}

    def number(entry):
        identity = (entry.word, entry.pos, entry.gender, tuple(entry.glosses))
        if identity not in numbers:
            numbers[identity] = len(entries)
            entries.append(entry.asdict() | {"key": key(entry.word), "short": [_shorten(g) for g in entry.glosses[:4]]})
        return numbers[identity]

    for s, (sentence, found) in enumerate(analysed):
        words = []
        for word, options in zip(sentence, found):
            for entry in options[:4]:
                states.setdefault(key(entry.word), status([entry], studied, known, saved))
            words.append({"text": word.text, "entries": [number(e) for e in options[:4]]})
        sentences.append({"start": sentence[0].start, "end": sentence[-1].end, "words": words})
        at = 0
        for line in cc.lines(sentence):
            lines.append({
                "start": line[0].start, "end": line[-1].end, "sentence": s, "first": at, "count": len(line),
            })
            at += len(line)
    file = video.folder / "session.json"
    file.write_text(json.dumps({
        "id": video.id, "title": video.title, "duration": video.duration, "video": str(video.file),
        "colors": COLORS, "entries": entries, "sentences": sentences, "lines": lines, "states": states,
    }, ensure_ascii=False))
    return file


def play(session):
    """Opens the player and waits until it's closed."""
    data = json.loads(Path(session).read_text())
    program = os.environ.get("GERMAN_COMMAND") or shutil.which("german") or os.path.abspath(sys.argv[0])
    done = subprocess.run(
        ["mpv", "--really-quiet", f"--script={Path(__file__).with_name('player.lua')}",
         f"--script-opts-append=german-session={session}", f"--script-opts-append=german-command={program}",
         f"--script-opts-append=german-spent={time_file()}",
         "--save-position-on-quit", f"--watch-later-dir={cache() / 'positions'}", "--watch-later-options=start",
         "--hwdec=auto-safe", "--sid=no", "--wayland-app-id=german-player", f"--title={data['title']}",
         *os.environ.get("GERMAN_MPV", "").split(), data["video"]],
        stdin=subprocess.DEVNULL, capture_output=True, text=True,
    )
    if done.returncode not in (0, 4):
        raise GermanError(f"The player failed: {(done.stderr or done.stdout).strip()[-300:]}")


def make_card(store, session, line, word, entry, gloss):
    """Saves a word from the player, with its sentence and how it sounded."""
    data = json.loads(Path(session).read_text())
    line, chosen = data["lines"][line], data["entries"][entry]
    sentence = data["sentences"][line["sentence"]]
    part = sentence if sentence["end"] - sentence["start"] <= LONGEST_CLIP else line
    first = 0 if part is sentence else line["first"]
    words = sentence["words"][first:] if part is sentence else sentence["words"][first : first + line["count"]]
    text = " ".join(
        f"<b>{html.escape(w['text'])}</b>" if first + i == word else html.escape(w["text"]) for i, w in enumerate(words)
    )
    start, end = max(0, part["start"] - 0.2), part["end"] + 0.4
    clip = f"easygerman-{data['id']}-{round(start * 1000)}-{chosen['key']}.mp3".replace(" ", "_").replace("/", "_")
    done = subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-ss", f"{start:.3f}", "-t", f"{end - start:.3f}", "-i", data["video"], "-vn",
         "-ac", "1", "-c:a", "libmp3lame", "-q:a", "4", str(store.clips / clip)],
        capture_output=True, text=True, stdin=subprocess.DEVNULL,
    )
    if done.returncode:
        raise GermanError(f"Couldn't cut the audio: {done.stderr.strip()[-200:]}")
    title = f"{chosen['article']} {chosen['word']}".strip()
    source = f'<a href="https://youtu.be/{data["id"]}?t={int(start)}">{html.escape(data["title"])}</a>'
    store.add_card(Card(
        chosen["word"], html.escape(title), html.escape(chosen["forms"]), html.escape(chosen["glosses"][gloss]),
        text, source, clip,
    ))
