"""The rules both quizzes share: which question comes next and when it returns.

A question has a `word`, to remember it by, and an `answer`.
"""

import random
from dataclasses import dataclass
from datetime import timedelta

INTERVALS = [0, 1, 4, 10, 25, 60, 120]  # days until a noun returns, by box
SOLID = 4  # from this box on you know it
HIDDEN = -1  # a noun you never want to see again
ENOUGH = 10  # missed nouns in one round; after that no new ones
QUICK = 3  # seconds; slower answers may be a guess or a long think


@dataclass
class Progress:
    box: int = 0
    due: str = ""
    seen: int = 0
    missed: int = 0


class Game:
    """One round. `nouns` come in the order they should be learned."""

    def __init__(self, nouns, progress, today, save=lambda word, progress: None, rng=None, quick=QUICK):
        self.today, self.save, self.random, self.quick = today, save, rng or random.Random(), quick
        self.progress = progress
        self.nouns = {n.word: n for n in reversed(nouns)}
        known = [n for n in self.nouns.values() if n.word in progress and progress[n.word].box != HIDDEN]
        self.due = [n for n in known if progress[n.word].due <= today.isoformat()]
        self.random.shuffle(self.due)
        self.due.sort(key=lambda n: progress[n.word].box)  # the shakiest first
        self.due_words = {n.word for n in self.due}
        new = [n for n in dict.fromkeys(nouns) if n.word not in progress and self.nouns[n.word] == n]
        self.new = []
        for start in range(0, len(new), 30):  # roughly in order, but not the same every time
            part = new[start:start + 30]
            self.random.shuffle(part)
            self.new += part
        self.again = []  # (turn, noun)
        self.turn = self.score = self.streak = self.best_streak = 0
        self.first, self.missed, self.repeats = {}, {}, {}
        self.current = None

    @property
    def answers(self):
        return len(self.first)

    @property
    def correct(self):
        return sum(self.first.values())

    @property
    def bonus(self):
        return min(1 + self.streak // 5, 5)

    def next(self):
        self.turn += 1
        self.current = self._pick()
        return self.current

    def _pick(self):
        ready = [i for i, (turn, noun) in enumerate(self.again) if turn <= self.turn]
        if ready:
            return self.again.pop(ready[0])[1]
        fresh = self.new and len(self.missed) < ENOUGH
        if self.due and (not fresh or self.random.random() < 0.7):
            return self.due.pop(0)
        if fresh:
            return self.new.pop(0)
        if self.again:
            return self.again.pop(0)[1]
        # Everything is done for today: practise, mostly what you miss most.
        rest = [n for n in self.nouns.values() if n != self.current and n.word in self.progress
                and self.progress[n.word].box != HIDDEN] or [self.current]
        return self.random.choices(rest, [1 + 3 * self.progress[n.word].missed for n in rest])[0]

    def _later(self, noun, turns):
        self.again.append((self.turn + turns, noun))

    def answer(self, chosen, seconds):
        """True if it's right. Only the first answer to each noun scores."""
        noun, word = self.current, self.current.word
        right, first = chosen == noun.answer, word not in self.first
        state = self.progress.get(word)
        new = state is None
        state = state or Progress()
        state.seen += 1
        if first:
            self.first[word] = right
        if right:
            self.streak += 1
            self.best_streak = max(self.best_streak, self.streak)
            if first:
                self.score += 10 * self.bonus
                if new:
                    state.box = 2 if seconds < self.quick else 1  # one in three guesses is right
                elif word in self.due_words and seconds < 2 * self.quick:
                    state.box = min(state.box + 1, len(INTERVALS) - 1)
                if new or word in self.due_words:
                    self._schedule(state)
            elif word in self.missed:
                state.box = 1
                self._schedule(state)
                self.repeats[word] = self.repeats.get(word, 0) + 1
                if self.repeats[word] < 2:
                    self._later(noun, 10)
        else:
            self.streak = 0
            self.missed[word] = noun
            self.repeats[word] = 0
            state.missed += 1
            state.box = 0
            self._schedule(state)
            self._later(noun, 4)
        self.progress[word] = state
        self.save(word, state)
        return right

    def _schedule(self, state):
        state.due = (self.today + timedelta(days=INTERVALS[state.box])).isoformat()

    def hide(self):
        """Never ask the current noun again."""
        word = self.current.word
        state = self.progress.setdefault(word, Progress())
        state.box, state.due = HIDDEN, self.today.isoformat()
        self.again = [(turn, n) for turn, n in self.again if n.word != word]
        self.missed.pop(word, None)
        self.save(word, state)
