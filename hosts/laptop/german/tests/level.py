"""How hard is each case? Lists words that are neither common, known nor explained."""

from german import anki
from german import captions as cc
from german.case import cases
from german.dictionary import SMALL, Dictionary, _frequency
from german.session import look_up

EASY = 5.0  # Zipf frequency; words this common are learned first


def hard_words(case, dictionary, studied):
    total, hard = 0, {}
    parts = [s.text + "\n" + s.again for s in case.scenes.values()] + [c.text for c in case.clues.values()]
    for text in parts + [text for _, text in case.links.values()]:
        for sentence, found in look_up(cc.sentences([cc.Word(t, 0, 0) for t in text.split()]), dictionary):
            for word, options in zip(sentence, found):
                if not options or word.core in case.names or word.core.removesuffix("s") in case.names:
                    continue
                total += 1
                entry = options[0]
                easy = entry.pos in SMALL or _frequency(entry.word) >= EASY or studied.get(entry.word.casefold()) == "known"
                if not easy and not any(o.word in case.words for o in options[:4]):
                    hard.setdefault(entry.word, []).append(word.core)
    return total, hard


if __name__ == "__main__":
    for case in cases():
        dictionary, used = Dictionary(), set()
        for scene in [*case.scenes.values(), *case.clues.values()]:
            for token in (scene.text + " " + getattr(scene, "again", "")).split():
                core = cc.Word(token, 0, 0).core
                used |= {core} | {e.word for first in (False, True) for e in dictionary.lookup(core, first)}
        print("explained but never used:", ", ".join(w for w in case.words if w not in used))
        total, hard = hard_words(case, Dictionary(), anki.studied())
        print(f"{case.title}: {total} words, {sum(map(len, hard.values()))} of them hard and not explained")
        print(", ".join(f"{w} ({len(f)})" for w, f in sorted(hard.items(), key=lambda x: _frequency(x[0]))))
