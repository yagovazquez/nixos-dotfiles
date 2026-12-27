# Cases for `detektiv`

One text file per case, played in alphabetical order. The tests check every
case: links, dead ends, and that it can be solved in time.

    title: ...            english: the title in English
    about: one or two sentences
    people: id=Name, ...  culprit: id
    names: other names, which aren't looked up in the dictionary
    evidence: clue ids that prove it (three have to be picked)

    * Wort = what it means here (shown under the scenes; for every hard word)

    % Part title | 10:30 | 12:30 | first scene | last scene
    Text: what to remember when you come back to this part.

    = scene: Place        a scene with choices is a place; without, a one-time event
    Text. Paragraphs are separated by an empty line.
    ~ Text for later visits to a place.
    + clue                what you get here
    - 10 Etwas machen (in English) > scene ?needed-clue !unless-clue

    @ clue: Title         "@ clue (Aussage): Title" for something a person said
    Text for the notebook.

    & clue + clue = clue  putting two together gives a third
    Text: the conclusion.

Endings are scenes: `ende-gut`, `ende-knapp`, `ende-schwach` for the culprit with
three, two or fewer good clues, `ende-<id>` for everyone else, and `wahrheit`.

Keep it at A2: short sentences, common words, and the same few hard words again
and again. `python tests/level.py` lists the words that still need a `*` line.
