import asyncio
from functools import partial

from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.color import Color
from textual.containers import Vertical
from textual.screen import ModalScreen, Screen
from textual.theme import Theme
from textual.widgets import DataTable, Footer, Input, Label, ProgressBar, Static

from . import anki, dictionary, session, usage, window, youtube
from .paths import GermanError
from .session import COLORS
from .store import Store

ARTICLE_COLORS = {"der": COLORS["blue"], "die": COLORS["red"], "das": COLORS["green"]}


def with_store(action):
    """Runs action(store) in a thread, with its own connection."""

    def run():
        store = Store()
        try:
            return action(store)
        finally:
            store.close()

    return asyncio.to_thread(run)


class AskLink(ModalScreen):
    BINDINGS = [Binding("escape", "dismiss", "Cancel")]

    def compose(self) -> ComposeResult:
        with Vertical(id="dialog"):
            yield Label("YouTube link of a video in German")
            yield Input(placeholder="https://www.youtube.com/watch?v=…")

    def on_input_submitted(self, event):
        if found := youtube.video_id(event.value):
            self.dismiss(youtube.Video(found, event.value))
        else:
            self.notify("That isn't a YouTube link.", severity="warning")


class Setup(Screen):
    """Only the first time: gets the dictionary."""

    def compose(self) -> ComposeResult:
        with Vertical(id="dialog"):
            yield Label("First time: getting the German dictionary (100 MB, once)")
            yield Label("", id="step")
            yield ProgressBar(total=1, show_eta=False)

    def on_mount(self):
        self.run_worker(self.install())

    async def install(self):
        def progress(step, done):
            self.app.call_from_thread(self.show, step, done)

        try:
            await asyncio.to_thread(dictionary.install, progress)
        except GermanError as e:
            self.app.exit(message=str(e), return_code=1)
        else:
            self.dismiss()

    def show(self, step, done):
        self.query_one("#step", Label).update(step)
        self.query_one(ProgressBar).update(progress=done)


class Videos(Screen):
    BINDINGS = [
        Binding("p", "link", "Paste a link"), Binding("r", "refresh", "Refresh"), Binding("q", "app.quit", "Quit"),
        Binding("j", "move(1)", show=False), Binding("k", "move(-1)", show=False),
    ]

    def compose(self) -> ComposeResult:
        yield Label("Easy German · newest videos", classes="title")
        yield DataTable(cursor_type="row", show_header=False)
        yield Static(id="status")
        yield Footer()

    def on_mount(self):
        self.videos = {}
        self.query_one(DataTable).add_columns("seen", "title", "length")
        self.action_refresh()

    def on_screen_resume(self):
        self.run_worker(self.show())

    def action_move(self, by):
        table = self.query_one(DataTable)
        table.move_cursor(row=table.cursor_row + by)

    def action_refresh(self):
        self.query_one(DataTable).loading = not self.videos
        self.run_worker(self.load(), exclusive=True, group="load")

    async def load(self):
        try:
            found = await asyncio.to_thread(youtube.latest)
        except GermanError as e:
            self.notify(str(e), severity="error")
        else:
            self.videos = {v.id: v for v in found}
            await self.show()
        self.query_one(DataTable).loading = False

    async def show(self):
        watched = await with_store(lambda s: s.watched())
        table = self.query_one(DataTable)
        row = table.cursor_row
        table.clear()
        for video in self.videos.values():
            minutes = f"{round(video.duration / 60)} min" if video.duration else ""
            table.add_row("✓" if video.id in watched else " ", video.title, minutes, key=video.id)
        table.move_cursor(row=row)

    def action_link(self):
        self.app.push_screen(AskLink(), lambda video: video and self.app.push_screen(Words(video)))

    def on_data_table_row_selected(self, event):
        self.app.push_screen(Words(self.videos[event.row_key.value]))


class Words(Screen):
    """The words of a video you probably don't know, while it downloads."""

    BINDINGS = [
        Binding("enter", "watch", "Watch", priority=True), Binding("k", "know", "I know this word"),
        Binding("u", "undo", "Undo"), Binding("r", "retry", "Retry"), Binding("escape,q", "leave", "Back"),
    ]

    def check_action(self, action, parameters):
        return self.failed if action == "retry" else True

    def __init__(self, video):
        super().__init__()
        self.video, self.words, self.analysed = video, {}, None
        self.job, self.ready, self.wanted, self.playing, self.undone = None, False, False, False, []
        self.failed = False

    def compose(self) -> ComposeResult:
        yield Label(self.video.title, classes="title", id="name", markup=False)
        yield Static("Reading the captions…", id="about")
        yield DataTable(cursor_type="row")
        yield Static(id="sentence", markup=False)
        yield Static(id="download", markup=False)
        yield ProgressBar(total=1, show_eta=False)
        yield Footer()

    def on_mount(self):
        table = self.query_one(DataTable)
        table.add_column("Word", width=30)
        table.add_column("Meaning", width=62)
        table.add_column("Said", width=6)
        self.run_worker(self.prepare())

    def on_unmount(self):
        if self.job:
            self.job.stop()

    async def prepare(self):
        def read():
            words = youtube.captions(self.video)
            return session.analyse(words, dictionary.Dictionary()), anki.studied()

        try:
            self.analysed, self.studied = await asyncio.to_thread(read)
        except GermanError as e:
            self.query_one("#about", Static).update(str(e))
            return
        self.query_one("#name", Label).update(self.video.title)
        await self.show()
        self.run_worker(self.download())

    async def show(self):
        known, saved = await with_store(lambda s: (s.known(), s.saved()))
        words, share = session.new_words(self.analysed, self.studied, known, saved)
        self.words = {w.entry.word: w for w in words[:25]}
        self.query_one("#about", Static).update(
            f"You probably know {share:.0%} of what is said. The most useful new words:"
            if words else "You know every word in this video."
        )
        table = self.query_one(DataTable)
        row = table.cursor_row
        table.clear()
        for word, new in self.words.items():
            entry = new.entry
            article = f"[{ARTICLE_COLORS.get(entry.article, COLORS['purple'])}]{entry.article}[/] " if entry.article else ""
            meaning = entry.glosses[0].replace("[", "\\[")
            table.add_row(f"{article}{word}", meaning if len(meaning) < 62 else meaning[:60] + "…", f"{new.count}×", key=word)
        table.move_cursor(row=row)

    def on_data_table_row_highlighted(self, event):
        word = self.words.get(event.row_key.value) if event.row_key else None
        self.query_one("#sentence", Static).update(f"„{word.sentence}“" if word else "")

    async def download(self):
        bar, label = self.query_one(ProgressBar), self.query_one("#download", Static)

        def show(done, detail):
            bar.update(progress=done)
            label.update(f"Downloading the video: {detail}")

        self.failed = False
        self.refresh_bindings()
        bar.display = True
        label.update("Downloading the video: asking YouTube…")
        self.job = youtube.Download(self.video, lambda *news: self.app.call_from_thread(show, *news))
        try:
            await asyncio.to_thread(self.job.run)
        except youtube.Stopped:
            return
        except GermanError as e:
            # It stays on screen: a bar that doesn't move looks like it's still trying.
            bar.display, self.failed = False, True
            label.update(f"The download failed: {e} Press r to try again.")
            self.refresh_bindings()
            return
        self.ready = True
        bar.display = False
        label.update("The video is ready: press Enter to watch.")
        if self.wanted:
            await self.watch()

    def action_retry(self):
        self.run_worker(self.download())

    def action_watch(self):
        if self.ready and not self.playing:
            self.run_worker(self.watch())
        elif not self.ready and self.analysed and not self.failed:
            self.wanted = True
            self.notify("It will start when the download finishes.")

    async def watch(self):
        self.playing, self.wanted = True, False

        def run():
            store = Store()
            try:
                known, saved = store.known(), store.saved()
            finally:
                store.close()
            file = session.write(self.video, self.analysed, self.studied, known, saved)
            with window.hidden():
                session.play(file)

        try:
            await asyncio.to_thread(run)
        except GermanError as e:
            self.notify(str(e), severity="error", timeout=10)
        self.playing = False
        await self.app.log_time()
        await self.show()
        await self.app.send_cards()

    def current(self):
        table = self.query_one(DataTable)
        if not table.row_count:
            return None
        return table.coordinate_to_cell_key(table.cursor_coordinate).row_key.value

    async def action_know(self):
        if word := self.current():
            await with_store(lambda s: s.set_known(word))
            self.undone.append(word)
            await self.show()

    async def action_undo(self):
        if self.undone:
            word = self.undone.pop()
            await with_store(lambda s: s.set_known(word, False))
            await self.show()

    def action_leave(self):
        if self.playing:
            self.notify("Close the video first.")
        elif self.app.single:
            self.app.exit()
        else:
            self.dismiss()


class GermanApp(App):
    TITLE = "German"
    ENABLE_COMMAND_PALETTE = False
    CSS = """
    .title { margin: 1 2 0 2; text-style: bold; color: $primary; }
    #about, #sentence, #status, #download { margin: 0 2; height: auto; }
    #about { margin: 0 2 1 2; } #sentence { color: $text-muted; margin: 1 2 0 2; min-height: 2; }
    DataTable { height: 1fr; margin: 0 1; }
    Words ProgressBar { margin: 0 2 1 2; }
    ModalScreen, Setup { align: center middle; background: $background 60%; }
    #dialog { width: 72; max-width: 95%; height: auto; border: round $primary; padding: 1 2; background: $background; }
    """

    def __init__(self, video=None):
        super().__init__()
        self.video, self.single, self.sending = video, bool(video), False
        self.register_theme(Theme(
            name="stylix", dark=Color.parse(COLORS["bg"]).brightness < 0.5, primary=COLORS["blue"],
            secondary=COLORS["purple"], accent=COLORS["orange"], success=COLORS["green"], warning=COLORS["yellow"],
            error=COLORS["red"], foreground=COLORS["fg"], background=COLORS["bg"], surface=COLORS["bg"],
            panel=COLORS["raised"],
        ))
        self.theme = "stylix"

    def on_mount(self):
        if dictionary.path().exists():
            self.start()
        else:
            self.push_screen(Setup(), self.start)

    def start(self, _=None):
        self.push_screen(Words(self.video) if self.video else Videos())
        self.set_interval(20, partial(self.send_cards, quiet=True))
        self.run_worker(self.send_cards())
        self.run_worker(self.log_time())  # if the app was closed before the player

    async def log_time(self):
        try:
            if message := await asyncio.to_thread(usage.log):
                self.notify(message)
        except GermanError as e:
            self.notify(str(e), severity="warning", timeout=10)

    async def send_cards(self, quiet=False):
        """Hands saved words to Anki whenever it's open."""
        if self.sending:
            return
        self.sending, status = True, ""
        try:
            sent = await with_store(anki.sync)
            if sent:
                self.notify(f"{sent} new word{'' if sent == 1 else 's'} in Anki, in the deck “{anki.DECK}”.")
        except anki.AnkiClosed:
            waiting = len(await with_store(lambda s: s.waiting()))
            status = f"{waiting} saved word{'' if waiting == 1 else 's'} waiting: open Anki and they go in by themselves."
        except GermanError as e:
            if not quiet:
                self.notify(str(e), severity="error", timeout=10)
            status = str(e)
        finally:
            self.sending = False
        for screen in self.screen_stack:
            for label in screen.query("#status"):
                label.update(status)
