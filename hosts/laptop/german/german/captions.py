"""Turns YouTube's captions (json3) into sentences and subtitle lines."""

import math
import re
from dataclasses import dataclass

LINE = 84  # characters that fit in two rows of subtitles
NOISE = re.compile(r"\[[^\]]*\]|>>+|♪")
ENDS = re.compile(r"[.?!…][\"“”»«')]*$")
# A full stop after these doesn't end the sentence ("am 3. Mai", "z.B.").
ABBREVIATION = re.compile(r"^\W*(\d+|\w|z\.\s?B|d\.\s?h|u\.\s?a|Dr|Prof|Nr|St|Str|ca|bzw|usw|evtl|inkl|Hr|Fr)\.$", re.I)
CORE = re.compile(r"^[^\w]*(.*?)[^\w]*$", re.S)


@dataclass
class Word:
    text: str  # as shown, with punctuation
    start: float
    end: float
    turn: bool = False  # someone else starts speaking

    @property
    def core(self):
        """Without the punctuation around it."""
        return CORE.match(self.text).group(1)


def words(captions):
    """Every spoken word with its time, in order."""
    pieces = []  # (start, end of its caption, text, new speaker)
    for event in captions.get("events", []):
        start = event.get("tStartMs", 0)
        end = start + event.get("dDurationMs", 0)
        for seg in event.get("segs") or []:
            if text := NOISE.sub(" ", seg.get("utf8", "")).strip():
                pieces.append((start + seg.get("tOffsetMs", 0), end, text, bool(seg.get("isSpeakerChange"))))
    pieces.sort(key=lambda p: p[0])

    result = []
    for i, (start, end, text, turn) in enumerate(pieces):
        if i + 1 < len(pieces):
            end = min(end, pieces[i + 1][0])
        tokens = text.split()
        # Hand-made captions only time whole lines: spread the words over it.
        total, at = sum(len(t) + 1 for t in tokens), start
        for token in tokens:
            length = max(end - start, 0) * (len(token) + 1) / total
            # The caption stays on screen long after the word was said.
            said = min(length, 350 + 90 * len(token))
            result.append(Word(token, at / 1000, (at + said) / 1000, turn))
            at, turn = at + length, False
    return [w for w in result if w.core]


def sentences(spoken, longest=40, pause=2.0):
    """Lists of words: up to a full stop, a long silence or `longest` words."""
    result, current = [], []
    for i, word in enumerate(spoken):
        current.append(word)
        following = spoken[i + 1] if i + 1 < len(spoken) else None
        if (
            following is None
            or following.turn
            or (ENDS.search(word.text) and not ABBREVIATION.match(word.text))
            or following.start - word.end > pause
            or len(current) >= longest
        ):
            result.append(current)
            current = []
    return result


def lines(sentence):
    """Splits a sentence so each part fits on screen, at a comma if possible."""
    total = sum(len(w.text) + 1 for w in sentence)
    target = total / math.ceil(total / LINE)
    result, current, length = [], [], 0
    for word in sentence:
        if current and length + len(word.text) > LINE:
            result.append(current)
            current, length = [], 0
        current.append(word)
        length += len(word.text) + 1
        left = total - sum(len(w.text) + 1 for part in result for w in part) - length
        if left > 12 and (length >= target or (length >= target * 0.6 and word.text.endswith(","))):
            result.append(current)
            current, length = [], 0
    return result + [current] if current else result
