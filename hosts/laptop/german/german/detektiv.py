"""`detektiv`: solve a case by reading. The rules are in case.py."""

import json
import sys

from rich.markup import escape
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import VerticalScroll
from textual.screen import Screen
from textual.widgets import Footer, OptionList, Static
from textual.widgets.option_list import Option

from . import dictionary, usage
from .app import Setup
from .case import PICKS, Play, cases, clock
from .paths import GermanError, data
from .reading import READING_CSS, Reading, ReadingApp
from .session import COLORS

ACTIVITY = "detective"  # in the tracker called German


def progress_file():
    return data() / "detektiv.json"


def load_progress():
    try:
        return json.loads(progress_file().read_text())
    except FileNotFoundError:
        return {}


def save_progress(progress):
    file = progress_file()
    new = file.with_suffix(".new")
    new.write_text(json.dumps(progress, ensure_ascii=False))
    new.replace(file)


class Home(Screen):
    BINDINGS = [Binding("r", "restart", "Von vorne (start again)"), Binding("q", "app.quit", "Beenden (quit)")]

    def compose(self) -> ComposeResult:
        yield Static("[bold]Detektiv[/]", classes="top")
        yield Static(
            "Lies die Geschichte und finde heraus, wer es war. Du hast nicht genug Zeit für alles.\n"
            "[dim](Read the story and find out who did it. There isn't time for everything, so choose well.\n"
            "Your case is always saved: you can stop whenever you want.)[/]", id="about",
        )
        yield OptionList(id="cases")
        yield Footer()

    def on_screen_resume(self):
        self.sure = None
        if self.app.dictionary:
            self.show()

    def show(self):
        found = self.query_one(OptionList)
        at = found.highlighted or 0
        found.clear_options()
        for case in self.app.cases:
            state = self.app.progress.get(case.id)
            if not state:
                now = "neu (new)"
            else:
                play = Play(case, state)
                if play.state.truth:
                    now = "gelöst (solved)" if play.solved else "Wahrheit gelesen (you read the truth)"
                else:
                    now = f"{play.part.title}, {clock(play.state.minutes)} Uhr"
            found.add_option(Option(f"[bold]{case.title}[/] ({case.info['english']})  [dim]{now}[/]\n{case.info['about']}\n"))
        found.highlighted = min(at, len(self.app.cases) - 1)
        found.focus()

    def on_option_list_option_selected(self, event):
        self.app.open_case(self.app.cases[event.option_index])

    def action_restart(self):
        case = self.app.cases[self.query_one(OptionList).highlighted or 0]
        if case.id not in self.app.progress:
            return
        if self.sure != case.id:
            self.sure = case.id
            self.notify("Wirklich von vorne anfangen? Dann drück noch einmal R. (Start again? Press R once more.)")
            return
        del self.app.progress[case.id]
        save_progress(self.app.progress)
        self.sure = None
        self.show()


class Story(Reading):
    BINDINGS = [
        Binding("n", "notebook", "Notizbuch (notebook)"), Binding("g", "log", "Gelesen (reread)"),
        Binding("escape,q", "dismiss", "Menü", key_display="Esc"),
        *[Binding(str(i), f"pick({i - 1})", show=False) for i in range(1, 10)],
    ]

    def compose(self) -> ComposeResult:
        yield Static(id="top", classes="top")
        yield VerticalScroll(id="text", can_focus=False)
        yield OptionList(id="choices")
        yield Static(id="meaning")
        yield Footer()

    async def on_mount(self):
        play = self.app.play
        # When you come back to a case: what it was about.
        again = len(play.state.seen) > 1 and not play.state.ending
        await self.show(f"Bisher (so far): {play.part.text}" if again else "")

    async def show(self, before=""):
        app, play = self.app, self.app.play
        state = play.state
        if state.ending:
            top = f"[bold]{play.scene.title}[/]"
        else:
            left = "keine Zeit mehr (no time left)" if not play.left else f"noch {play.left} Minuten ({play.left} min left)"
            top = f"[bold]{play.scene.title}[/]  [dim]{play.part.title}[/]  {clock(state.minutes)} Uhr, {left}"
        self.query_one("#top", Static).update(top)
        texts = [(before, "dim"), (play.text, "")]
        if play.fresh:
            titles = ", ".join(self.app.play.case.clues[c].title for c in play.fresh)
            texts.append((f"Neu im Notizbuch (new in your notebook): {titles}", COLORS["orange"]))
        if state.truth:
            found, every = play.conclusions()
            texts.append((f"Im Notizbuch hast du {found} von {every} Verbindungen gefunden. "
                          f"(You found {found} of {every} connections.)", COLORS["orange"]))
        await self.read(texts, state.shown)
        app.keep()

        self.actions = []  # (text, what to do)
        if state.truth:
            self.actions.append(("Zurück zum Menü  [dim](back to the menu)[/]", self.dismiss))
        elif state.ending:
            if not play.solved:
                self.actions.append(("Noch einmal nachdenken  [dim](think again)[/]", play.think_again))
            self.actions.append(("Die Wahrheit lesen  [dim](read what really happened)[/]", play.tell_truth))
        elif state.accusing or play.scene.id == play.case.parts[-1].last:
            self.actions.append(("Sagen, wer es war  [dim](say who did it)[/]", self.accuse))
        elif choices := play.choices():
            for c in choices:
                english = f"  [dim]({escape(c.english)})[/]" if c.english else ""
                cost = f"  {c.minutes} Min." if c.minutes else ""
                self.actions.append((f"{escape(c.text)}{english}{cost}", lambda c=c: play.choose(c)))
        elif play.scene.id == play.part.last:
            following = play.case.parts[state.part + 1].title
            self.actions.append((f"Weiter: {following}  [dim](go on; a good moment for a break)[/]", play.forward))
        else:
            self.actions.append(("Weiter  [dim](continue)[/]" if play.left else "Die Zeit ist um  [dim](time is up)[/]", play.forward))
        choices = self.query_one("#choices", OptionList)
        choices.clear_options()
        choices.add_options([f"[dim]{i if i < 10 else ' '}[/] {text}" for i, (text, _) in enumerate(self.actions, 1)])
        choices.highlighted = 0
        choices.focus()

    async def on_option_list_option_selected(self, event):
        event.stop()
        await self.action_pick(event.option_index)

    async def action_pick(self, number):
        if number >= len(self.actions):
            return
        action = self.actions[number][1]
        action()
        if action not in (self.dismiss, self.accuse):
            await self.show()

    def accuse(self):
        if not self.app.play.state.accusing:
            self.app.play.forward()
        self.app.push_screen(Accuse(), self.accused)

    async def accused(self, done):
        if done:
            await self.show()

    def action_notebook(self):
        self.app.push_screen(Notebook())

    def action_log(self):
        self.app.push_screen(Log())


class Listed(Reading):
    """A list on top, and below it the text of the chosen line."""

    TITLE_TEXT = ""

    def compose(self) -> ComposeResult:
        yield Static(self.TITLE_TEXT, id="top", classes="top")
        yield OptionList(id="list")
        yield VerticalScroll(id="text", can_focus=False)
        yield Static(id="meaning")
        yield Footer()

    def fill(self, lines, at=0):
        found = self.query_one("#list", OptionList)
        found.clear_options()
        found.add_options(lines)
        if lines:
            found.highlighted = min(at, len(lines) - 1)
        found.focus()

    async def on_option_list_option_highlighted(self, event):
        await self.read([(self.text_of(event.option_index), "")])


class Log(Listed):
    TITLE_TEXT = "[bold]Schon gelesen[/]  [dim](what you have read)[/]"
    BINDINGS = [Binding("escape,q,g", "dismiss", "Zurück (back)", key_display="Esc")]

    def on_mount(self):
        case = self.app.play.case
        self.scenes = [case.scenes[s] for s in reversed(self.app.play.state.seen)]
        self.fill([escape(s.title) for s in self.scenes])

    def text_of(self, number):
        return self.scenes[number].text


class Notebook(Listed):
    TITLE_TEXT = "[bold]Notizbuch[/]  Drück Enter auf zwei Notizen, die zusammenpassen.\n" \
                 "[dim](Notebook: press Enter on two notes that fit together. “Aussage” = somebody said it, ★ = you worked it out)[/]"
    BINDINGS = [Binding("t", "hint", "Tipp (hint)"), Binding("escape,q,n", "dismiss", "Zurück (back)", key_display="Esc")]

    def on_mount(self):
        self.chosen = None
        self.show()

    def show(self, at=0):
        case = self.app.play.case
        drawn = {clue for clue, _ in case.links.values()}  # worked out by you
        self.clues = [case.clues[c] for c in reversed(self.app.play.state.clues)]
        lines = []
        for clue in self.clues:
            mark = "●" if clue.id == self.chosen else "★" if clue.id in drawn else " "
            said = "  [dim]Aussage[/]" if clue.said else ""
            lines.append(f"{mark} {escape(clue.title)}{said}")
        self.fill(lines, at)

    def text_of(self, number):
        return f"{self.clues[number].title}:\n\n{self.clues[number].text}"

    def on_option_list_option_selected(self, event):
        clue, at = self.clues[event.option_index].id, event.option_index
        if self.chosen in (None, clue):
            self.chosen = clue if self.chosen is None else None
            self.show(at)
            return
        new, text = self.app.play.combine(self.chosen, clue)
        self.chosen = None
        if new:
            self.app.keep()
            title = self.app.play.case.clues[new].title
            self.notify(text, title=f"Neu (new): {title}", timeout=12)
            self.show()
        else:
            self.notify(text, severity="warning")
            self.show(at)

    def action_hint(self):
        clue = self.app.play.hint()
        if clue:
            self.query_one("#list", OptionList).highlighted = [c.id for c in self.clues].index(clue)
            self.notify("Diese Notiz passt zu einer anderen. Lies sie noch einmal. (This note fits with another one.)")
        else:
            self.notify("Im Moment passt nichts mehr zusammen. (Nothing else fits together for now.)")


class Accuse(Listed):
    BINDINGS = [Binding("escape,q", "dismiss(False)", "Noch warten (not yet)", key_display="Esc")]

    def on_mount(self):
        play = self.app.play
        self.person, self.picked = None, []
        self.people = list(play.case.people.items())
        self.clues = [play.case.clues[c] for c in reversed(play.state.clues)]
        self.show()

    def show(self, at=0):
        top = self.query_one("#top", Static)
        if not self.person:
            top.update("[bold]Wer war es?[/]  [dim](Who did it?)[/]")
            self.fill([escape(name) for _, name in self.people], at)
            return
        name = self.app.play.case.people[self.person]
        top.update(f"[bold]{escape(name)}[/]: Wähle deine {PICKS} besten Beweise ({len(self.picked)} von {PICKS})\n"
                   f"[dim](Choose your {PICKS} best pieces of evidence against {escape(name)}.)[/]")
        self.fill([
            f"{'✓' if c.id in self.picked else ' '} {escape(c.title)}"
            + ("  [dim]Aussage[/]" if c.said else "") for c in self.clues
        ], at)

    def text_of(self, number):
        return self.clues[number].text if self.person else ""

    def on_option_list_option_selected(self, event):
        at = event.option_index
        if not self.person:
            self.person = self.people[at][0]
            self.show()
            return
        clue = self.clues[at].id
        self.picked.remove(clue) if clue in self.picked else self.picked.append(clue)
        if len(self.picked) == PICKS:
            self.app.play.accuse(self.person, self.picked)
            self.dismiss(True)
        else:
            self.show(at)


class DetektivApp(ReadingApp):
    TITLE = "Detektiv"
    ACTIVITY = ACTIVITY
    CSS = READING_CSS + """
    #about { margin: 0 2 1 2; }
    #text { height: 1fr; margin: 0 2; }
    #choices { height: auto; max-height: 13; }
    #list { height: auto; max-height: 50%; border-top: none; border-bottom: solid $panel; margin-bottom: 1; }
    #cases { height: 1fr; border-top: none; }
    """

    def __init__(self):
        super().__init__()
        self.cases, self.progress = cases(), load_progress()
        self.play = None

    def on_mount(self):
        self.set_interval(1, self.tick)
        if dictionary.path().exists():
            self.run_worker(self.start())
        else:
            self.push_screen(Setup(), lambda _: self.run_worker(self.start()))

    async def start(self):
        await self.push_screen(Home())
        await self.load()
        self.screen.show()

    def busy(self):
        return self.play is not None

    @property
    def source(self):
        return f"Detektiv: {self.play.case.title}"

    def open_case(self, case):
        self.play, self.names, self.words = Play(case, self.progress.get(case.id)), case.names, case.words
        self.push_screen(Story(), self.closed)

    def closed(self, _=None):
        self.play = None

    def keep(self):
        self.progress[self.play.case.id] = self.play.saved()
        save_progress(self.progress)


def main():
    if len(sys.argv) > 1:
        sys.exit("detektiv: a detective story in German. It takes no options.")
    DetektivApp().run()
    try:
        if message := usage.log(ACTIVITY):
            print(message)
    except GermanError as e:
        sys.exit(str(e))
