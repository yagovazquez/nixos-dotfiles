"""`detektiv`: solve a case by reading. The rules are in case.py."""

import asyncio
import html
import json
import sys
import time

from rich.markup import escape
from rich.style import Style
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import VerticalScroll
from textual.screen import Screen
from textual.widgets import Footer, OptionList, Static
from textual.widgets.option_list import Option

from . import anki, dictionary, usage
from . import captions as cc
from .app import ARTICLE_COLORS, Setup, with_store
from .case import PICKS, Play, cases, clock
from .dictionary import SMALL, Dictionary, Entry, _frequency
from .paths import GermanError, data
from .session import BASIC, COLORS, look_up, status
from .store import Card, Store, key
from .theme import stylix

ACTIVITY = "detective"  # in the tracker called German
ENOUGH = 3  # times a hard word is explained without asking
AWAY = 180  # seconds without a key or click; after that you aren't reading
MARKS = {"deck": COLORS["cyan"], "saved": COLORS["yellow"]}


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


class Paragraph(Static):
    def __init__(self, analysed, first, screen_status, style=""):
        super().__init__(classes="paragraph")
        self.analysed, self.first, self.status, self.style_ = analysed, first, screen_status, style

    @property
    def link_style(self):
        return Style.null()  # a word keeps its own colour; only the mouse underlines it

    def draw(self, cursor=None):
        number, parts = self.first, []
        for sentence, found in self.analysed:
            for word, options in zip(sentence, found):
                text = escape(word.text)
                if options:
                    mark = MARKS.get(self.status(options))
                    style = "reverse" if number == cursor else mark or ""
                    text = f"[@click=screen.word({number})]{text}[/]"
                    text = f"[{style}]{text}[/]" if style else text
                parts.append(text)
                number += 1
        text = " ".join(parts)
        self.update(f"[{self.style_}]{text}[/]" if self.style_ else text)


class Reading(Screen):
    """A text whose words can be looked up and saved."""

    BINDINGS = [
        Binding("left", "move(-1)", show=False, priority=True),
        Binding("right", "move(1)", show=False, priority=True),
        Binding("tab", "rare(1)", "Schwer (hard word)", key_display="Tab", priority=True),
        Binding("shift+tab", "rare(-1)", show=False, priority=True),
        Binding("m", "meaning", "Bedeutung", show=False),
        Binding("s", "save", "Speichern (save)"),
        Binding("space,pagedown", "page(1)", show=False, priority=True),
        Binding("pageup", "page(-1)", show=False, priority=True),
    ]

    def __init__(self):
        super().__init__()
        self.words, self.cursor, self.option = [], None, 0

    def status(self, options):
        app = self.app
        return status(options, app.studied, app.known, app.saved)

    def explain(self, options, word):
        """The hard word of the case this is, if any, comes first."""
        words = self.app.words
        entry = next((o for o in options[:6] if o.word in words), None)
        if entry:
            return entry, [entry, *(o for o in options if o is not entry)]
        if word.core in words:  # the dictionary doesn't have it
            entry = Entry(word.core, "", glosses=[words[word.core]])
            return entry, [entry, *options]
        return None, options

    async def read(self, texts, shown=None):
        """Shows [(text, style)]; an empty line starts a new paragraph.

        Below come the hard words in English. `shown` counts how often each was
        there, to stop when you have seen it enough.
        """
        self.words, self.cursor, paragraphs = [], None, []
        names, explained = self.app.names, self.app.words
        glosses = {}  # {hard word: what to show}
        for text, style in texts:
            for part in filter(None, (p.strip() for p in text.split("\n\n"))):
                sentences = cc.sentences([cc.Word(t, 0, 0) for t in part.split()])
                analysed = [
                    (sentence, [[] if w.core.removesuffix("s") in names or w.core in names else f
                                for w, f in zip(sentence, found)])
                    for sentence, found in look_up(sentences, self.app.dictionary)
                ]
                for sentence, found in analysed:
                    for i, word in enumerate(sentence):
                        entry, found[i] = self.explain(found[i], word)
                        if entry and self.app.studied.get(key(entry.word)) != "known":
                            glosses[entry.word] = f"[b]{escape(entry.title)}[/b] = {escape(explained[entry.word])}"
                paragraph = Paragraph(analysed, len(self.words), self.status, style)
                for sentence, found in analysed:
                    self.words += [(paragraph, sentence, i, options) for i, options in enumerate(found)]
                paragraph.draw()
                paragraphs.append(paragraph)
        if shown is not None:
            glosses = {word: text for word, text in glosses.items() if shown.get(word, 0) < ENOUGH}
            shown.update({word: shown.get(word, 0) + 1 for word in glosses})
        if glosses:
            paragraphs.append(Static("  ·  ".join(glosses.values()), classes="paragraph glosses"))
        box = self.query_one("#text", VerticalScroll)
        await box.remove_children()
        await box.mount(*paragraphs)
        box.scroll_home(animate=False)
        self.show_meaning()

    def action_word(self, number):
        old = self.words[self.cursor][0] if self.cursor is not None else None
        self.cursor, self.option = number, 0
        paragraph = self.words[number][0]
        if old and old is not paragraph:
            old.draw()
        paragraph.draw(number)
        paragraph.scroll_visible(animate=False)
        self.show_meaning()

    def _step(self, by, wanted):
        at = self.cursor if self.cursor is not None else (-1 if by > 0 else len(self.words))
        while 0 <= (at := at + by) < len(self.words):
            if self.words[at][3] and wanted(self.words[at][3][0]):
                return self.action_word(at)

    def action_move(self, by):
        self._step(by, lambda entry: True)

    def action_rare(self, by):
        self._step(by, lambda e: e.pos not in SMALL and e.pos not in ("name", "intj") and _frequency(e.word) < BASIC)

    def action_page(self, by):
        self.query_one("#text", VerticalScroll).scroll_page_down(animate=False) if by > 0 else self.query_one(
            "#text", VerticalScroll).scroll_page_up(animate=False)

    def action_meaning(self):
        if self.cursor is not None:
            self.option = (self.option + 1) % len(self.words[self.cursor][3][:4])
            self.show_meaning()

    def entry(self):
        return self.words[self.cursor][3][self.option]

    def show_meaning(self):
        box = self.query_one("#meaning", Static)
        if self.cursor is None:
            box.update("[dim]Klick auf ein Wort oder drück ← → (click a word or press ← → to see what it means)[/]")
            return
        entry, options = self.entry(), self.words[self.cursor][3][:4]
        title = escape(entry.word)
        if entry.article:
            title = f"[{ARTICLE_COLORS.get(entry.article, COLORS['fg'])}]{entry.article}[/] {title}"
        forms = f" [dim]· {escape(entry.forms)}[/]" if entry.forms else ""
        more = f"  [dim]({self.option + 1}/{len(options)}, M: andere Bedeutung, other meaning)[/]" if len(options) > 1 else ""
        saved = f"  [{COLORS['yellow']}]gespeichert (saved)[/]" if key(entry.word) in self.app.saved else ""
        here = self.app.words.get(entry.word)
        glosses = [g for g in entry.glosses[:3] if g != here]
        here = f"[bold]{escape(here)}[/]  [dim]{escape('; '.join(glosses))}[/]" if here else escape("; ".join(glosses))
        box.update(f"[bold]{title}[/]{forms}{more}{saved}\n{here}")

    async def action_save(self):
        if self.cursor is None:
            return
        app, entry = self.app, self.entry()
        paragraph, sentence, at, _ = self.words[self.cursor]
        if key(entry.word) in app.saved:
            if app.store.remove_card(entry.word):
                app.saved.discard(key(entry.word))
                self.notify(f"{entry.word}: nicht mehr gespeichert (not saved any more)")
            else:
                self.notify(f"{entry.word} ist schon in Anki (already in Anki).")
        else:
            text = " ".join(
                f"<b>{html.escape(w.text)}</b>" if i == at else html.escape(w.text) for i, w in enumerate(sentence)
            )
            app.store.add_card(Card(
                entry.word, html.escape(entry.title), html.escape(entry.forms), html.escape(app.words.get(entry.word) or entry.glosses[0]), text,
                html.escape(f"Detektiv: {app.play.case.title}"), "",
            ))
            app.saved.add(key(entry.word))
            app.run_worker(app.send_cards(), group="anki", exclusive=True)
        paragraph.draw(self.cursor)
        self.show_meaning()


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


class DetektivApp(App):
    TITLE = "Detektiv"
    ENABLE_COMMAND_PALETTE = False
    CSS = """
    .top { margin: 1 2; }
    #about { margin: 0 2 1 2; }
    #text { height: 1fr; margin: 0 2; }
    .paragraph { margin-bottom: 1; max-width: 100;
        link-style-hover: underline; link-color-hover: $primary; link-background-hover: $background; }
    OptionList, OptionList:focus { background: $background; background-tint: $background 0%; border: none; border-top: solid $panel; margin: 0 1; padding: 0 1; }
    .glosses { color: $text-muted; border-left: outer $panel; padding-left: 1; }
    #choices { height: auto; max-height: 13; }
    #list { height: auto; max-height: 50%; border-top: none; border-bottom: solid $panel; margin-bottom: 1; }
    #cases { height: 1fr; border-top: none; }
    #meaning { height: 4; margin: 0 2; border-top: solid $panel; }
    Setup { align: center middle; }
    #dialog { width: 72; max-width: 95%; height: auto; border: round $primary; padding: 1 2; }
    """

    def __init__(self):
        super().__init__()
        self.store, self.cases, self.progress = Store(), cases(), load_progress()
        self.dictionary, self.play, self.names, self.words = None, None, set(), {}
        self.studied, self.known, self.saved = {}, self.store.known(), self.store.saved()
        self.active = self.ticked = time.monotonic()
        self.spent = 0
        self.register_theme(stylix())
        self.theme = "stylix"

    def on_mount(self):
        self.set_interval(1, self.tick)
        if dictionary.path().exists():
            self.run_worker(self.start())
        else:
            self.push_screen(Setup(), lambda _: self.run_worker(self.start()))

    async def start(self):
        def read():
            _frequency("Haus")  # loads the word list, which takes a moment
            try:
                return anki.studied()
            except GermanError:
                return {}  # Anki is busy; the words just aren't coloured

        await self.push_screen(Home())
        self.studied = await asyncio.to_thread(read)
        self.dictionary = Dictionary()
        self.screen.show()
        self.run_worker(self.log_time())  # left over if the window was closed
        self.run_worker(self.send_cards(), group="anki", exclusive=True)

    def tick(self):
        now = time.monotonic()
        if self.play and now - self.active < AWAY:
            self.spent += min(now - self.ticked, 5)
        self.ticked = now
        if self.spent > 30:  # little by little, in case the window is closed
            self.hand_over()

    def hand_over(self):
        usage.add(self.spent, ACTIVITY)
        self.spent = 0

    async def on_event(self, event):
        if event.__class__.__name__ in ("Key", "MouseDown", "MouseScrollDown", "MouseScrollUp"):
            self.active = time.monotonic()
        await super().on_event(event)

    def on_unmount(self):
        if self.spent:
            self.hand_over()

    def open_case(self, case):
        self.play, self.names, self.words = Play(case, self.progress.get(case.id)), case.names, case.words
        self.push_screen(Story(), self.closed)

    def closed(self, _=None):
        self.play = None

    def keep(self):
        self.progress[self.play.case.id] = self.play.saved()
        save_progress(self.progress)

    async def send_cards(self):
        try:
            await with_store(anki.sync)
        except GermanError:
            pass  # they wait for Anki; `german` sends them too

    async def log_time(self):
        try:
            if message := await asyncio.to_thread(usage.log, ACTIVITY):
                self.notify(message)
        except GermanError as e:
            self.notify(str(e), severity="warning", timeout=10)


def main():
    if len(sys.argv) > 1:
        sys.exit("detektiv: a detective story in German. It takes no options.")
    DetektivApp().run()
    try:
        if message := usage.log(ACTIVITY):
            print(message)
    except GermanError as e:
        sys.exit(str(e))
