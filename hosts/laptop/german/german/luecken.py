"""`luecken`: sentences with a gap, as many as you like. The sentences are in sentences.py."""

import sys
import time

from rich.markup import escape
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import VerticalScroll
from textual.screen import Screen
from textual.widgets import Footer, OptionList, Static
from textual.widgets.option_list import Option

from . import anki, dictionary, sentences, usage
from .app import Setup
from .game import HIDDEN, SOLID, Game, Progress
from .paths import GermanError
from .reading import READING_CSS, Reading, ReadingApp
from .session import COLORS
from .store import key

ACTIVITY = "cloze"  # in the tracker called German
ROUND = 20  # questions
QUICK = 10  # seconds to read a sentence and answer it without doubting
NEW = 200  # new questions at hand in a round; more than anybody needs
MODES = [
    ("mixed", "Gemischt", "mixed", "a bit of everything"),
    ("mine", "Meine Wörter", "my words", "the ones you are learning in Anki, and the ones you saved"),
    ("common", "Häufige Wörter", "common words", "the most used words, step by step"),
    ("grammar", "Grammatik", "grammar", "der, den or dem? mich or mir?"),
]


class Question:
    """A word or a piece of grammar to ask for. The game chooses when."""

    def __init__(self, name):
        self.word, self.task = name, None  # "w:Treppe" or "g:123"

    @property
    def answer(self):
        return self.task.answer


class Home(Screen):
    BINDINGS = [
        *[Binding(str(i), f"play({i - 1})", show=False) for i in range(1, len(MODES) + 1)],
        Binding("q,escape", "app.quit", "Beenden (quit)", key_display="q"),
    ]

    def compose(self) -> ComposeResult:
        yield Static("[bold]Lückentext[/]  [dim](fill the gap)[/]", classes="top")
        yield Static("Einen Moment… (one moment)", id="about")
        yield OptionList(id="modes")
        yield Footer()

    def on_screen_resume(self):
        if self.app.ready:
            self.show()

    def show(self):
        app, today = self.app, usage.day(time.time()).isoformat()
        seen = [p for p in app.progress.values() if p.box != HIDDEN]
        self.query_one("#about", Static).update(
            f"{sum(p.seen for p in seen)} Sätze (sentences) · {sum(p.box >= SOLID for p in seen)} gelernt (learned)\n"
            f"[dim]A round is {ROUND} sentences, and there is no daily limit. What you miss comes back.[/]"
        )
        modes = self.query_one(OptionList)
        at = modes.highlighted or 0
        modes.clear_options()
        for number, (mode, german, english, about) in enumerate(MODES, 1):
            due = sum(app.belongs(name, mode) and p.box != HIDDEN and p.due <= today for name, p in app.progress.items())
            again = f"  {due} zu wiederholen (to review)" if due else ""
            modes.add_option(Option(f"[dim]{number}[/] [bold]{german}[/] ({english}){again}\n  [dim]{about}[/]\n"))
        modes.highlighted = at
        modes.focus()

    def on_option_list_option_selected(self, event):
        self.action_play(event.option_index)

    def action_play(self, number):
        if self.app.ready:
            self.app.play(MODES[number][0])


class Ask(Reading):
    BINDINGS = [
        *[Binding(str(i), f"pick({i - 1})", show=False) for i in range(1, 5)],
        Binding("space", "next", show=False, priority=True), Binding("enter", "enter", show=False, priority=True),
        Binding("x", "hide", "Nie wieder (never again)"), Binding("escape,q", "stop", "Stopp", key_display="Esc"),
    ]

    def __init__(self, game):
        super().__init__()
        self.game, self.answered, self.asked = game, None, 0

    def compose(self) -> ComposeResult:
        yield Static(id="top", classes="top")
        yield VerticalScroll(id="text", can_focus=False)
        yield Static(id="english", markup=False)
        yield OptionList(id="choices")
        yield Static(id="result")
        yield Static(id="meaning")
        yield Footer()

    async def on_mount(self):
        await self.ask()

    def top(self):
        game = self.game
        bonus = f" · ×{game.bonus}" if game.bonus > 1 else ""
        self.query_one("#top", Static).update(
            f"[bold]{min(game.turn, ROUND)}[/] von {ROUND}  [dim]·[/]  {game.score} Punkte (points)  [dim]·[/]"
            f"  {game.streak} richtig hintereinander (in a row){bonus}"
        )

    async def ask(self):
        question = self.game.next()
        seen = self.app.progress.get(question.word)
        question.task = self.app.task(question.word, seen.seen if seen else 0)
        self.answered = None
        await self.read([(question.task.gap, "bold")])
        self.query_one("#english", Static).update(question.task.english)
        self.query_one("#result", Static).update("")
        self.options()
        self.top()
        self.asked = time.monotonic()

    def options(self):
        task, lines = self.game.current.task, []
        for number, option in enumerate(task.options, 1):
            mark, style = f"[dim]{number}[/]", ""
            if self.answered is not None and option == task.answer:
                mark, style = "✓", COLORS["green"]
            elif option == self.answered:
                mark, style = "✗", COLORS["red"]
            text = f"{mark} {escape(option)}"
            lines.append(f"[{style}]{text}[/]" if style else text)
        choices = self.query_one("#choices", OptionList)
        choices.clear_options()
        choices.add_options(lines)
        # After answering nothing is selected, so the colours can be seen.
        choices.highlighted = 0 if self.answered is None else None
        choices.focus()

    async def on_option_list_option_selected(self, event):
        event.stop()
        await self.action_pick(event.option_index)

    async def action_enter(self):
        if self.answered is not None:
            await self.action_next()
        elif (chosen := self.query_one("#choices", OptionList).highlighted) is not None:
            await self.action_pick(chosen)

    async def action_pick(self, number):
        task = self.game.current.task
        if self.answered is not None or number >= len(task.options):
            return
        self.answered = task.options[number]
        right = self.game.answer(self.answered, time.monotonic() - self.asked)
        await self.read([(task.text, "bold")])
        self.action_word(task.at)  # shows what it means
        self.options()
        verdict = f"[{COLORS['green']}]Richtig! (right)[/]" if right else f"[{COLORS['red']}]Falsch (wrong)[/]: {escape(task.answer)}"
        if not task.word and (why := self.why()):
            verdict += f"  [not bold]{escape(why)}[/]"
        self.query_one("#result", Static).update(f"[bold]{verdict}[/]  [dim]Enter → weiter (continue)[/]")
        self.top()

    def why(self):
        """For an article: its noun, and the case if there is no doubt."""
        task = self.game.current.task
        for _, sentence, i, options in self.words[task.at + 1:task.at + 3]:
            if options and options[0].pos == "noun":
                return sentences.explain(task.answer, options[0], sentence[i].core)
        return ""

    async def action_next(self):
        if self.answered is None:
            return
        if self.game.turn >= ROUND:
            self.finish()
        else:
            await self.ask()

    async def action_hide(self):
        self.game.hide()
        if self.game.turn >= ROUND:
            self.finish()
        else:
            await self.ask()

    def action_stop(self):
        self.finish() if self.game.answers else self.dismiss()

    def finish(self):
        self.app.switch_screen(Result(self.game))


class Result(Reading):
    BINDINGS = [Binding("enter", "again", "Weiter üben (keep practising)"), Binding("escape,q", "dismiss", "Menü (menu)", key_display="Esc")]

    def __init__(self, game):
        super().__init__()
        self.game = game

    def compose(self) -> ComposeResult:
        yield Static(id="top", classes="top")
        yield VerticalScroll(id="text", can_focus=False)
        yield Static(id="meaning")
        yield Footer()

    async def on_mount(self):
        game = self.game
        self.query_one("#top", Static).update(
            f"[bold]{game.score} Punkte (points)[/]\n{game.correct} von {game.answers} richtig (right)"
            f" · beste Serie (best streak) {game.best_streak}"
        )
        texts = [("Diese Sätze kommen wieder (these come back):", "dim")] if game.missed else []
        for question in game.missed.values():
            texts += [(question.task.text, ""), (f"({question.task.english})", "dim")]
        await self.read(texts or [("Alles richtig. Sehr gut!", "")])

    def action_again(self):
        self.app.switch_screen(Ask(self.app.game()))


class LueckenApp(ReadingApp):
    TITLE = "Lückentext"
    ACTIVITY = ACTIVITY
    source = "Tatoeba"
    CSS = READING_CSS + """
    #about { margin: 0 2 1 2; }
    #modes { height: 1fr; border-top: none; }
    #text { height: 1fr; margin: 0 2; }
    Ask #text { height: auto; max-height: 30%; margin: 1 2 0 2; }
    #english { margin: 0 2 1 2; color: $text-muted; }
    #choices { height: auto; }
    #result { height: 1fr; margin: 1 2; }
    """

    def __init__(self):
        super().__init__()
        self.ready, self.mode, self.sentences = False, "mixed", None
        self.progress = {name: Progress(*row) for name, row in self.store.clozes().items()}
        self.mine, self.common = [], []

    def on_mount(self):
        self.set_interval(1, self.tick)
        self.run_worker(self.start())

    async def start(self):
        if not dictionary.path().exists():
            await self.push_screen_wait(Setup())
        if not sentences.path().exists():
            await self.push_screen_wait(Setup("getting the German sentences (45 MB, once)", sentences.install))
        await self.push_screen(Home())
        await self.load()
        self.sentences = sentences.Sentences()
        self.choose_words()
        self.ready = True
        self.screen.show()

    def choose_words(self):
        try:
            learning = anki.learning()
        except GermanError:
            learning = []  # Anki is busy
        self.mine = self.sentences.words(dict.fromkeys([*sorted(self.saved), *learning]))
        mine = set(self.mine)
        known = {word for word, state in self.studied.items() if state == "known"} | self.known
        self.common = [w for w in self.sentences.common() if w not in mine and key(w) not in known]

    def busy(self):
        return isinstance(self.screen, (Ask, Result))

    def belongs(self, name, mode):
        if mode == "mixed":
            return True
        if name.startswith("g:"):
            return mode == "grammar"
        return mode == ("mine" if name[2:] in self.mine else "common")

    def task(self, name, turn):
        if name.startswith("g:"):
            return self.sentences.grammar_task(int(name[2:]))
        return self.sentences.word_task(name[2:], turn)

    def new(self, mode):
        """New questions, in the order to learn them."""
        def words(some):
            return [f"w:{w}" for w in some if f"w:{w}" not in self.progress][:NEW]

        lists = []
        if mode in ("mixed", "mine"):
            lists.append(words(self.mine))
        if mode in ("mixed", "common"):
            lists.append(words(self.common))
        if mode in ("mixed", "grammar"):
            lists.append([n for g in self.sentences.grammar(NEW) if (n := f"g:{g}") not in self.progress])
        longest = max(map(len, lists))
        return [some[i] for i in range(longest) for some in lists if i < len(some)]  # taking turns

    def game(self):
        names = [n for n in self.progress if self.belongs(n, self.mode) and self.task(n, 0)] + self.new(self.mode)
        return Game([Question(n) for n in names], self.progress, usage.day(time.time()), self.keep, quick=QUICK)

    def play(self, mode):
        self.mode = mode
        self.push_screen(Ask(self.game()))

    def keep(self, name, state):
        self.store.save_cloze(name, state.box, state.due, state.seen, state.missed)


def main():
    if len(sys.argv) > 1:
        sys.exit("luecken: German sentences with a gap. It takes no options.")
    LueckenApp().run()
    try:
        if message := usage.log(ACTIVITY):
            print(message)
    except GermanError as e:
        sys.exit(str(e))
