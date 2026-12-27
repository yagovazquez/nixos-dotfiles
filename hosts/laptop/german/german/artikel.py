"""`artikel`: three minutes of der, die or das."""

import asyncio
import sys
import time

from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import Screen
from textual.widgets import Footer, Label, ProgressBar, Static

from . import anki, dictionary, nouns, usage
from .app import Setup
from .dictionary import ARTICLES
from .game import HIDDEN, SOLID, Game, Progress
from .paths import GermanError
from .session import COLORS
from .store import Store
from .theme import stylix

SECONDS = 180
ACTIVITY = "genders"  # in the tracker called German
GENDER_COLORS = {"m": COLORS["blue"], "f": COLORS["red"], "n": COLORS["green"]}


def colored(noun):
    return f"[bold {GENDER_COLORS[noun.gender]}]{noun.article}[/] [bold]{noun.word}[/]"


class Home(Screen):
    BINDINGS = [Binding("enter", "play", "Play"), Binding("r", "rules", "Rules"), Binding("q", "app.quit", "Quit")]

    def compose(self) -> ComposeResult:
        with Vertical(classes="middle"):
            yield Label(" ".join(f"[bold {GENDER_COLORS[g]}]{a}[/]" for g, a in ARTICLES.items()), classes="big")
            yield Static("Loading your words…", id="stats")
        yield Footer()

    def on_screen_resume(self):
        if self.app.nouns:
            self.show()

    def show(self):
        app, today = self.app, usage.day(time.time()).isoformat()
        seen = [p for p in app.progress.values() if p.box != HIDDEN]
        due = sum(p.due <= today for p in seen)
        solid = sum(p.box >= SOLID for p in seen)
        self.query_one("#stats", Static).update(
            f"{len(seen)} nouns seen · {solid} solid · {due} to review today\nBest score: {app.store.best_score()}\n\n"
            "Three minutes. The nouns you miss come back.\nPress Enter to start."
        )

    def action_play(self):
        if self.app.nouns:
            self.app.push_screen(Play())

    def action_rules(self):
        if self.app.nouns:
            self.app.push_screen(Rules())


class Rules(Screen):
    BINDINGS = [Binding("escape,q,r", "dismiss", "Back"), Binding("j,down", "scroll(1)", show=False),
                Binding("k,up", "scroll(-1)", show=False)]

    def compose(self) -> ComposeResult:
        text = ["Endings that tell you the gender, counted over the most used nouns.\n"]
        for rule in self.app.reasons.table():
            color = GENDER_COLORS[rule.gender]
            text.append(f"[bold {color}]{'-' + rule.ending:<8}[/]{rule.share:>4.0%} [{color}]{ARTICLES[rule.gender]}[/]"
                        f"   [dim]{', '.join(n.word for n in rule.examples[:3])}[/]")
            if rule.exceptions:
                text.append(f"{'':<8}  but {', '.join(n.title for n in rule.exceptions[:4])}")
        text.append("\nA compound takes the gender of its last part: die Tür → die Haustür")
        with VerticalScroll(can_focus=True):
            yield Static("\n".join(text), id="rules")
        yield Footer()

    def action_scroll(self, by):
        self.query_one(VerticalScroll).scroll_relative(y=by * 3, animate=False)


class Answer(Static):
    def __init__(self, gender, hint):
        super().__init__(f"[bold]{ARTICLES[gender]}[/]\n[dim]{hint}[/]", id=f"answer-{gender}", classes="answer")
        self.gender = gender

    def on_click(self):
        self.screen.action_answer(self.gender)


class Play(Screen):
    BINDINGS = [
        Binding("left,1,j", "answer('f')", "die", show=False), Binding("down,2,k", "answer('n')", "das", show=False),
        Binding("right,3,l", "answer('m')", "der", show=False), Binding("space", "pause", "Pause"),
        Binding("x", "hide", "Never ask this one"), Binding("escape", "stop", "Stop"),
    ]

    def __init__(self):
        super().__init__()
        app = self.app
        self.game = Game(app.nouns, app.progress, usage.day(time.time()), app.save)
        self.left, self.ticked, self.asked, self.spent = SECONDS, time.monotonic(), time.monotonic(), 0
        self.correcting, self.paused, self.over = False, False, False

    def compose(self) -> ComposeResult:
        yield Static(id="score")
        yield ProgressBar(total=SECONDS, show_eta=False, show_percentage=False)
        with Vertical(classes="middle"):
            yield Static(id="noun")
            yield Static(id="meaning", markup=False)
            with Horizontal(id="answers"):
                yield Answer("f", "← 1")
                yield Answer("n", "↓ 2")
                yield Answer("m", "→ 3")
            yield Static(id="feedback")
        yield Footer()

    def on_mount(self):
        self.ask()
        self.set_interval(0.1, self.tick)

    def on_unmount(self):
        usage.add(self.spent, ACTIVITY)

    def tick(self):
        now = time.monotonic()
        passed, self.ticked = min(now - self.ticked, 1), now
        # Waiting counts as playing for a minute; then you've probably left.
        if not self.paused and now - self.asked < 60:
            self.spent += passed
        if self.paused or self.correcting or self.over:
            return
        self.left -= passed
        self.query_one(ProgressBar).update(progress=max(0, self.left))
        if self.left <= 0:
            self.finish()

    def ask(self):
        noun = self.game.next()
        self.asked, self.correcting = time.monotonic(), False
        self.query_one("#noun", Static).update(f"[bold]{noun.word}[/]")
        self.query_one("#meaning", Static).update(noun.meaning)
        for answer in self.query(Answer):
            answer.remove_class("right", "dimmed")
        self.show_score()

    def show_score(self):
        game = self.game
        bonus = f" · ×{game.bonus}" if game.bonus > 1 else ""
        self.query_one("#score", Static).update(f"[bold]{game.score}[/] points · {game.streak} in a row{bonus}")

    def action_answer(self, gender):
        if self.paused or self.over:
            return
        noun, feedback = self.game.current, self.query_one("#feedback", Static)
        if self.correcting:  # type the right one before going on
            if gender == noun.gender:
                feedback.update("")
                self.ask()
            return
        if self.game.answer(gender, time.monotonic() - self.asked):
            feedback.update(f"[{COLORS['green']}]✓[/] {colored(noun)}")
            self.ask()
            return
        self.correcting, self.asked = True, time.monotonic()
        plural = f" · {noun.plural}" if noun.plural else ""
        self.query_one("#noun", Static).update(f"{colored(noun)}[dim]{plural}[/]")
        for answer in self.query(Answer):
            answer.add_class("right" if answer.gender == noun.gender else "dimmed")
        why = self.app.reasons.why(noun) or "No rule for this one: learn it with its article"
        feedback.update(f"{why}\n[dim]Press {noun.article} to go on[/]")
        self.show_score()

    def action_pause(self):
        self.paused = not self.paused
        self.asked = time.monotonic()
        self.query_one(".middle").visible = not self.paused
        self.query_one("#score", Static).update("Paused: Space to go on") if self.paused else self.show_score()

    def action_hide(self):
        if not self.paused and not self.over:
            self.game.hide()
            self.query_one("#feedback", Static).update("")
            self.ask()

    def action_stop(self):
        self.finish() if self.game.answers else self.dismiss()

    def finish(self):
        if not self.over:
            self.over = True
            self.app.switch_screen(Result(self.game))


class Result(Screen):
    BINDINGS = [Binding("enter", "again", "Play again"), Binding("escape,q", "dismiss", "Back")]

    def __init__(self, game):
        super().__init__()
        self.game, store = game, self.app.store
        self.record = game.score > store.best_score()
        if game.answers:
            store.add_round(game.score, game.answers, game.correct)

    def compose(self) -> ComposeResult:
        game = self.game
        yield Static(
            f"[bold]{game.score} points[/]" + (f"  [{COLORS['yellow']}]New record![/]" if self.record else "")
            + f"\n{game.correct} of {game.answers} nouns right · best streak {game.best_streak}", id="summary",
        )
        with VerticalScroll():
            if game.missed:
                yield Static("\n".join(
                    ["These come back soon:\n"]
                    + [f"{colored(n)}  [dim]{n.meaning}[/]" + (f"\n   {why}" if (why := self.app.reasons.why(n)) else "")
                       for n in game.missed.values()]
                ), id="missed")
            else:
                yield Static("You didn't miss any. Sehr gut!" if game.answers else "", id="missed")
        yield Footer()

    def action_again(self):
        self.app.switch_screen(Play())


class ArtikelApp(App):
    TITLE = "Der Die Das"
    ENABLE_COMMAND_PALETTE = False
    CSS = """
    .middle { align: center middle; height: 1fr; }
    .big, #stats, #noun, #meaning, #feedback, #score, #summary { width: 100%; text-align: center; }
    .big { margin-bottom: 1; }
    #score { margin-top: 1; }
    #noun { height: 1; } #meaning { height: 1; color: $text-muted; margin-bottom: 1; }
    #answers { height: 4; width: 100%; align: center middle; }
    .answer { width: 13; height: 4; margin: 0 1; text-align: center; border: round $panel; }
    #answer-m { border: round $primary; color: $primary; }
    #answer-f { border: round $error; color: $error; }
    #answer-n { border: round $success; color: $success; }
    .dimmed { opacity: 25%; }
    #answer-m.right { background: $primary; color: $background; }
    #answer-f.right { background: $error; color: $background; }
    #answer-n.right { background: $success; color: $background; }
    #feedback { height: 3; margin-top: 1; }
    #summary { margin: 1 0; }
    #missed, #rules { margin: 0 2; }
    Play ProgressBar { margin: 0 2; width: 100%; } Play Bar { width: 1fr; }
    Setup { align: center middle; }
    #dialog { width: 72; max-width: 95%; height: auto; border: round $primary; padding: 1 2; }
    """

    def __init__(self):
        super().__init__()
        self.nouns, self.progress, self.reasons, self.store = [], {}, None, Store()
        self.register_theme(stylix())
        self.theme = "stylix"

    def on_mount(self):
        if dictionary.path().exists():
            self.run_worker(self.start())
        else:
            self.push_screen(Setup(), lambda _: self.run_worker(self.start()))

    async def start(self):
        await self.push_screen(Home())  # ready before the words arrive
        self.run_worker(self.load())
        self.run_worker(self.log_time())  # left over if the window was closed

    async def load(self):
        def read():
            try:
                cards = anki.definitions()
            except GermanError:
                cards = []  # Anki is busy; the common nouns are still there
            mine = nouns.from_decks(cards)
            return list(dict.fromkeys(mine + [n for n in nouns.common() if n.word not in {m.word for m in mine}]))

        self.nouns = await asyncio.to_thread(read)
        self.reasons = nouns.Reasons(self.nouns)
        self.progress = {word: Progress(*row) for word, row in self.store.nouns().items()}
        if isinstance(self.screen, Home):
            self.screen.show()

    def save(self, word, state):
        self.store.save_noun(word, state.box, state.due, state.seen, state.missed)

    async def log_time(self):
        try:
            if message := await asyncio.to_thread(usage.log, ACTIVITY):
                self.notify(message)
        except GermanError as e:
            self.notify(str(e), severity="warning", timeout=10)


def main():
    if len(sys.argv) > 1:
        sys.exit("artikel: der, die or das. It takes no options; press r inside for the rules.")
    ArtikelApp().run()
    try:
        if message := usage.log(ACTIVITY):
            print(message)
    except GermanError as e:
        sys.exit(str(e))
