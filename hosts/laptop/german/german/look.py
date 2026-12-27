"""`german look WORD`: the dictionary on its own, for the popup on Super+Shift+L."""

import difflib
import os
import re
import textwrap

from .dictionary import Dictionary, _frequency
from .paths import GermanError
from .session import COLORS

GENDERS = {"der": COLORS["blue"], "die": COLORS["red"], "das": COLORS["green"]}
KINDS = {"adj": "adjective", "adv": "adverb", "prep": "preposition", "conj": "conjunction", "pron": "pronoun",
         "intj": "interjection", "num": "number", "det": "determiner"}
ENTRIES, MEANINGS, SIMILAR = 6, 8, 10


def paint(text, color, bold=False):
    red, green, blue = (int(color[i:i + 2], 16) for i in (1, 3, 5))
    return f"\x1b[{'1;' if bold else ''}38;2;{red};{green};{blue}m{text}\x1b[0m"


def fold(word):
    """How somebody without umlauts on the keyboard would write it."""
    word = word.casefold()  # ß -> ss
    for umlaut, plain in (("ä", "a"), ("ö", "o"), ("ü", "u"), ("ae", "a"), ("oe", "o"), ("ue", "u")):
        word = word.replace(umlaut, plain)
    return word


def find(dictionary, text):
    """(entries, other words that look alike)"""
    # "der Tisch" and "sich freuen" are fine too.
    word = re.sub(r"^(der|die|das|ein|eine|sich|zu)\s+(?=\S)", "", text.strip(), flags=re.I)
    found = list(dictionary.lookup(word, first=True))
    found += [e for e in dictionary.lookup(word[:1].upper() + word[1:]) if e not in found]
    wanted, here = fold(word), {e.word for e in found}
    every = {}
    for other, in dictionary.db.execute("SELECT DISTINCT word FROM entry"):
        if abs(len(other) - len(word)) <= 3 and other[:1].casefold() in (word[:1].casefold(), *fold(other[:1])):
            every.setdefault(fold(other), []).append(other)
    same = [w for w in every.get(wanted, []) if w not in here]
    if not found and same:
        found = [e for w in same for e in dictionary.lookup(w)]
        return found, []
    if found:
        return found, same
    close = difflib.get_close_matches(wanted, every, n=3 * SIMILAR, cutoff=0.7)
    return [], sorted((w for c in close for w in every[c]), key=_frequency, reverse=True)[:SIMILAR]


def show(entry, width):
    title = f"{paint(entry.article, GENDERS.get(entry.article, COLORS['fg']), True)} " if entry.article else ""
    title += paint(entry.word, COLORS["fg"], True)
    about = KINDS.get(entry.pos, entry.pos)
    if entry.forms:
        about += f" · {'plural ' if entry.pos == 'noun' else ''}{entry.forms}"
    lines = [f"{title}  {paint(about, COLORS['dim'])}"]
    for number, gloss in enumerate(entry.glosses[:MEANINGS], 1):
        lines.append(textwrap.fill(gloss, width, initial_indent=f"  {number}. ", subsequent_indent="     "))
    return "\n".join(lines)


def look(text):
    if not text.strip():
        raise GermanError("Which word? For example: german look Treppe")
    try:
        width = min(os.get_terminal_size(2).columns - 2, 100)
    except OSError:
        width = 90
    found, similar = find(Dictionary(), text)
    parts = [show(entry, width) for entry in found[:ENTRIES]]
    if not found:
        parts.append(f"“{text.strip()}” isn't in the dictionary.")
    if similar:
        parts.append(paint("Similar: ", COLORS["dim"]) + ", ".join(similar))
    return "\n" + "\n\n".join(parts) + "\n"
