"""The detective game without its screens: reading a case and playing it.

The format of the case files is explained in cases/README.md.
"""

import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .paths import GermanError

FOLDER = Path(__file__).with_name("cases")
PICKS = 3  # pieces of evidence for the accusation


@dataclass
class Choice:
    minutes: int
    text: str
    english: str
    to: str
    needs: list[str]
    unless: list[str]


@dataclass
class Scene:
    id: str
    title: str
    text: str = ""
    again: str = ""
    clues: list[str] = field(default_factory=list)
    choices: list[Choice] = field(default_factory=list)


@dataclass
class Clue:
    id: str
    title: str
    said: bool  # by a person, so it may be a lie
    text: str = ""


@dataclass
class Part:
    title: str
    start: int  # minutes since midnight
    end: int
    first: str
    last: str
    text: str = ""


@dataclass
class Case:
    id: str
    info: dict = field(default_factory=dict)
    parts: list[Part] = field(default_factory=list)
    scenes: dict[str, Scene] = field(default_factory=dict)
    clues: dict[str, Clue] = field(default_factory=dict)
    links: dict[frozenset, tuple[str, str]] = field(default_factory=dict)
    words: dict[str, str] = field(default_factory=dict)  # the hard ones, in English

    @property
    def title(self):
        return self.info["title"]

    @property
    def people(self):
        return dict(p.strip().split("=") for p in self.info["people"].split(","))

    @property
    def names(self):
        everyone = " ".join([*self.people.values(), self.info.get("names", "").replace(",", " ")])
        return set(everyone.split())

    @property
    def evidence(self):
        return set(self.info["evidence"].split())


def _minutes(clock):
    hours, minutes = clock.strip().split(":")
    return int(hours) * 60 + int(minutes)


def clock(minutes):
    return f"{minutes // 60}:{minutes % 60:02}"


def parse(text, name="case"):
    case, target, again = Case(name), None, False
    pending = None  # the link whose text comes next

    def add(line):
        attribute = "again" if again else "text"
        setattr(target, attribute, getattr(target, attribute) + line + "\n")

    for number, line in enumerate(text.splitlines(), 1):
        try:
            if not case.parts and (found := re.fullmatch(r"(\w+): (.+)", line)):
                case.info[found[1]] = found[2]
            elif not case.parts and (found := re.fullmatch(r"\* (\S+) = (.+)", line)):
                case.words[found[1]] = found[2]
            elif line.startswith("% "):
                title, start, end, first, last = (p.strip() for p in line[2:].split("|"))
                target, again, pending = Part(title, _minutes(start), _minutes(end), first, last), False, None
                case.parts.append(target)
            elif found := re.fullmatch(r"= ([\w-]+): (.+)", line):
                target, again, pending = Scene(found[1], found[2]), False, None
                if found[1] in case.scenes:
                    raise ValueError("this scene exists twice")
                case.scenes[found[1]] = target
            elif found := re.fullmatch(r"@ ([\w-]+)( \(Aussage\))?: (.+)", line):
                target, again, pending = Clue(found[1], found[3], bool(found[2])), False, None
                case.clues[found[1]] = target
            elif found := re.fullmatch(r"& ([\w-]+) \+ ([\w-]+) = ([\w-]+)", line):
                pending = frozenset((found[1], found[2]))
                case.links[pending] = (found[3], "")
            elif line.startswith("+ "):
                target.clues.append(line[2:].strip())
            elif line.startswith("- "):
                found = re.fullmatch(r"- (\d+) (.+?)(?: \(([^()]*)\))? > ([\w-]+)((?: [?!][\w-]+)*)", line)
                conditions = found[5].split()
                target.choices.append(Choice(
                    int(found[1]), found[2], found[3] or "", found[4], [c[1:] for c in conditions if c[0] == "?"],
                    [c[1:] for c in conditions if c[0] == "!"],
                ))
            elif pending:
                clue, before = case.links[pending]
                case.links[pending] = (clue, f"{before} {line}".strip())
            elif target:
                if line.startswith("~ "):
                    again, line = True, line[2:]
                add(line)
            elif line.strip():
                raise ValueError("text outside of a scene")
        except (AttributeError, TypeError, ValueError) as e:
            raise GermanError(f"{name}, line {number}: {line!r} can't be read ({e})") from e
    for item in [*case.parts, *case.scenes.values(), *case.clues.values()]:
        item.text = item.text.strip()
    for scene in case.scenes.values():
        scene.again = scene.again.strip()
    return case


def cases():
    return [parse(file.read_text(), file.stem) for file in sorted(FOLDER.glob("*.txt"))]


@dataclass
class State:
    part: int = 0
    scene: str = ""
    back: str = ""  # the place to return to after an event
    minutes: int = 0
    clues: list[str] = field(default_factory=list)
    seen: list[str] = field(default_factory=list)
    revisit: bool = False
    accusing: bool = False
    ending: str = ""
    truth: bool = False  # reading what really happened
    shown: dict[str, int] = field(default_factory=dict)  # how often a hard word was explained


class Play:
    def __init__(self, case, state=None):
        self.case, self.fresh = case, []  # clues found just now
        self.state = State(**state) if state else State()
        if not self.state.scene:
            self._begin(0)

    def saved(self):
        return asdict(self.state)

    @property
    def part(self):
        return self.case.parts[self.state.part]

    @property
    def scene(self):
        state = self.state
        return self.case.scenes["wahrheit" if state.truth else state.ending or state.scene]

    @property
    def text(self):
        return self.scene.again if self.state.revisit and self.scene.again else self.scene.text

    @property
    def left(self):
        return max(0, self.part.end - self.state.minutes)

    def _begin(self, part):
        self.state.part, self.state.minutes = part, self.case.parts[part].start
        self._enter(self.part.first)

    def _enter(self, scene):
        state = self.state
        state.revisit = scene in state.seen
        state.scene = scene
        if not state.revisit:
            state.seen.append(scene)
        self.fresh = [c for c in self.scene.clues if c not in state.clues]
        state.clues += self.fresh
        if self.scene.choices:
            state.back = scene

    def choices(self):
        """What can be done here. If nothing, `forward` goes on."""
        if not self.left:
            return []
        have, seen = set(self.state.clues), self.state.seen
        return [
            c for c in self.scene.choices
            if set(c.needs) <= have and not set(c.unless) & have
            and (c.to not in seen or self.case.scenes[c.to].choices)
        ]

    def choose(self, choice):
        self.state.minutes += choice.minutes
        self._enter(choice.to)

    def forward(self):
        """After an event: back to the place, or on when the time is up."""
        state = self.state
        if state.scene == self.part.last:
            if state.part + 1 < len(self.case.parts):
                self._begin(state.part + 1)
            else:
                state.accusing = True
        elif not self.left:
            self._enter(self.part.last)
        else:
            self._enter(state.back)

    def combine(self, one, two):
        """(new clue or None, what you think about it)"""
        clue, text = self.case.links.get(frozenset((one, two)), (None, ""))
        if not clue:
            return None, "Das passt nicht zusammen. (These two don't fit together.)"
        if clue in self.state.clues:
            return None, "Das weißt du schon. (You already know that.)"
        self.state.clues.append(clue)
        return clue, text

    def hint(self):
        """A clue that goes with another one you have, or None."""
        have = set(self.state.clues)
        for pair, (clue, _) in self.case.links.items():
            if pair <= have and clue not in have:
                return next(c for c in self.state.clues if c in pair)
        return None

    def accuse(self, person, clues):
        good = len(set(clues) & self.case.evidence)
        if person != self.case.info["culprit"]:
            ending = f"ende-{person}"
        else:
            ending = "ende-gut" if good >= PICKS else "ende-knapp" if good == PICKS - 1 else "ende-schwach"
        self.state.ending, self.state.accusing = ending, False

    @property
    def solved(self):
        return self.state.ending in ("ende-gut", "ende-knapp")

    def think_again(self):
        """After a wrong accusation: back to the last scene."""
        self.state.ending, self.state.accusing = "", True

    def tell_truth(self):
        self.state.truth = True

    def conclusions(self):
        """(found, all) of what can be worked out in the notebook."""
        every = {clue for clue, _ in self.case.links.values()}
        return len(every & set(self.state.clues)), len(every)
