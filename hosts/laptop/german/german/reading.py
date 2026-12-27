"""German text on screen whose words can be looked up and saved to Anki."""

import asyncio
import html
import time

from rich.markup import escape
from rich.style import Style
from textual.app import App
from textual.binding import Binding
from textual.containers import VerticalScroll
from textual.screen import Screen
from textual.widgets import Static

from . import anki, usage
from . import captions as cc
from .app import ARTICLE_COLORS, with_store
from .dictionary import SMALL, Dictionary, Entry, _frequency
from .paths import GermanError
from .session import BASIC, COLORS, look_up, status
from .store import Card, Store, key
from .theme import stylix

ENOUGH = 3  # times a hard word is explained without asking
AWAY = 180  # seconds without a key or click; after that you aren't reading
MARKS = {"deck": COLORS["cyan"], "saved": COLORS["yellow"]}
READING_CSS = """
    .top { margin: 1 2; }
    .paragraph { margin-bottom: 1; max-width: 100;
        link-style-hover: underline; link-color-hover: $primary; link-background-hover: $background; }
    OptionList, OptionList:focus { background: $background; background-tint: $background 0%; border: none; border-top: solid $panel; margin: 0 1; padding: 0 1; }
    .glosses { color: $text-muted; border-left: outer $panel; padding-left: 1; }
    #meaning { height: 4; margin: 0 2; border-top: solid $panel; }
    Setup { align: center middle; }
    #dialog { width: 72; max-width: 95%; height: auto; border: round $primary; padding: 1 2; }
"""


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
                html.escape(app.source), "",
            ))
            app.saved.add(key(entry.word))
            app.run_worker(app.send_cards(), group="anki", exclusive=True)
        paragraph.draw(self.cursor)
        self.show_meaning()


class ReadingApp(App):
    """What the programs with a Reading screen share: your words, and the time you spend."""

    ENABLE_COMMAND_PALETTE = False
    ACTIVITY = ""  # in the tracker called German
    source = ""  # where a saved word comes from

    def __init__(self):
        super().__init__()
        self.store, self.dictionary = Store(), None
        self.names, self.words = set(), {}  # not to look up; explained by hand
        self.studied, self.known, self.saved = {}, self.store.known(), self.store.saved()
        self.active = self.ticked = time.monotonic()
        self.spent = 0
        self.register_theme(stylix())
        self.theme = "stylix"

    async def load(self):
        def read():
            _frequency("Haus")  # loads the word list, which takes a moment
            try:
                return anki.studied()
            except GermanError:
                return {}  # Anki is busy; the words just aren't coloured

        self.studied = await asyncio.to_thread(read)
        self.dictionary = Dictionary()
        self.run_worker(self.log_time())  # left over if the window was closed
        self.run_worker(self.send_cards(), group="anki", exclusive=True)

    def busy(self):
        return True

    def tick(self):
        now = time.monotonic()
        if self.busy() and now - self.active < AWAY:
            self.spent += min(now - self.ticked, 5)
        self.ticked = now
        if self.spent > 30:  # little by little, in case the window is closed
            self.hand_over()

    def hand_over(self):
        usage.add(self.spent, self.ACTIVITY)
        self.spent = 0

    async def on_event(self, event):
        if event.__class__.__name__ in ("Key", "MouseDown", "MouseScrollDown", "MouseScrollUp"):
            self.active = time.monotonic()
        await super().on_event(event)

    def on_unmount(self):
        if self.spent:
            self.hand_over()

    async def send_cards(self):
        try:
            await with_store(anki.sync)
        except GermanError:
            pass  # they wait for Anki; `german` sends them too

    async def log_time(self):
        try:
            if message := await asyncio.to_thread(usage.log, self.ACTIVITY):
                self.notify(message)
        except GermanError as e:
            self.notify(str(e), severity="warning", timeout=10)
