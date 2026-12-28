"""The full-screen app."""

import os
import shlex
import subprocess
import tempfile
from datetime import date, timedelta

from rich.text import Text
from textual import events
from textual.app import App
from textual.binding import Binding
from textual.color import Color
from textual.containers import Container, Horizontal, Vertical, VerticalScroll
from textual.message import Message
from textual.screen import ModalScreen, Screen
from textual.theme import Theme
from textual.widget import Widget
from textual.widgets import Button, Checkbox, Footer, Input, Label, OptionList, Select, SelectionList, Static
from textual.widgets.option_list import Option

from .db import COLORS, TrackerError
from .stats import DAY, average, fmt, fmt_day, parse_amount, scale, streaks

WEEK = timedelta(days=7)


def _slot(name, default):
    # The stylix palette, exported by home/theme.nix.
    return os.environ.get(f"NIX_THEME_{name}") or default


BG, RAISED, SELECTED, DIM, FG = (
    _slot("BASE00", "#16161e"), _slot("BASE01", "#292e42"), _slot("BASE02", "#263152"),
    _slot("BASE04", "#a9b1d6"), _slot("BASE05", "#c0caf5"),
)
PALETTE = {
    "red": _slot("BASE08", "#f7768e"), "orange": _slot("BASE09", "#ff9e64"),
    "yellow": _slot("BASE0A", "#e0af68"), "green": _slot("BASE0B", "#9ece6a"),
    "cyan": _slot("BASE0C", "#7dcfff"), "blue": _slot("BASE0D", "#7aa2f7"),
    "purple": _slot("BASE0E", "#bb9af7"),
}


def shade(color, level):
    """Level 0 is an empty box, 5 the full color."""
    if level == 0:
        return RAISED
    amount = (0.3, 0.47, 0.64, 0.82, 1)[level - 1]
    return Color.parse(RAISED).blend(Color.parse(PALETTE[color]), amount).hex6


def start(target):
    """Start a program, file path (spaces are fine) or link on its own, so that it
    outlives this window. Returns the process and the file with its errors."""
    path = os.path.expanduser(target)
    if "://" in target:
        command = ["xdg-open", target]
    elif os.path.isfile(path):
        command = [path] if os.access(path, os.X_OK) else ["xdg-open", path]
    else:
        command = shlex.split(path)
    errors = tempfile.TemporaryFile()
    return subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=errors,
                            start_new_session=True), errors


def bar(value, biggest, width):
    return "█" * max(1, round(width * value / biggest)) if value > 0 else ""


class Heatmap(Widget, can_focus=True):
    """A year of days: one column per week, Monday at the top."""

    LEFT = 5  # room for the weekday names
    DEFAULT_CSS = "Heatmap { height: 8; }"

    class Picked(Message):
        def __init__(self, day):
            super().__init__()
            self.day = day

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.totals, self.color = {}, "green"
        self.scale = None
        self.cursor = self.today = date.today()
        self.last_week = None  # Monday of the rightmost column

    @property
    def weeks(self):
        return max(1, min(53, (self.size.width - self.LEFT) // 2))

    @property
    def first_week(self):
        return self.last_week - WEEK * (self.weeks - 1)

    def show(self, totals, scale, color, cursor, today):
        self.totals, self.scale, self.color = totals, scale, color
        self.cursor, self.today = cursor, today
        self.scroll_to_cursor()
        self.refresh()

    def scroll_to_cursor(self):
        """Stay on the latest weeks unless the cursor is further back."""
        monday = self.cursor - DAY * self.cursor.weekday()
        newest = self.today - DAY * self.today.weekday()
        if self.last_week is None or monday > newest - WEEK * self.weeks:
            self.last_week = newest
        elif monday > self.last_week:
            self.last_week = monday
        elif monday < self.first_week:
            self.last_week = min(newest, monday + WEEK * (self.weeks - 1))

    def on_resize(self):
        self.scroll_to_cursor()

    def render(self):
        if self.scale is None:
            return Text()
        weeks, start = self.weeks, self.first_week
        header = [" "] * (self.LEFT + 2 * weeks + 2)
        free = 0
        for w in range(weeks):
            first = next((d for d in (start + WEEK * w + DAY * i for i in range(7)) if d.day == 1), None)
            at = self.LEFT + 2 * w
            # The last column has room for three letters at most, or not even that.
            label = str(first.year) if first and first.month == 1 and w < weeks - 1 else f"{first:%b}" if first else ""
            if first and at >= free and at + len(label) <= self.size.width:
                header[at:at + len(label)] = label
                free = at + len(label) + 1
        text = Text("".join(header)[:self.LEFT + 2 * weeks + 1].rstrip() + "\n", style=DIM, no_wrap=True)
        for row in range(7):
            text.append(f"{('Mon', '', 'Wed', '', 'Fri', '', 'Sun')[row]:<{self.LEFT - 1}}", DIM)
            for w in range(weeks + 1):
                day = start + WEEK * w + DAY * row
                # The gap left of each box holds the cursor's brackets.
                text.append("[" if day == self.cursor else "]" if day - WEEK == self.cursor else " ", f"bold {FG}")
                if w < weeks and day <= self.today:
                    text.append("■", shade(self.color, self.scale.level(self.totals.get(day, 0))))
                elif w < weeks:
                    text.append(" ")
            if row < 6:
                text.append("\n")
        return text

    def on_click(self, event: events.Click):
        at = event.get_content_offset(self)
        if at is None:  # on the border
            return
        week, row = (at.x - self.LEFT) // 2, at.y - 1
        if 0 <= week < self.weeks and 0 <= row < 7:
            day = self.first_week + WEEK * week + DAY * row
            if day <= self.today:
                self.post_message(self.Picked(day))


# --- dialogs ---


class Dialog(ModalScreen):
    BINDINGS = [Binding("escape", "dismiss(None)", "Close")]
    TITLE = ""

    def compose(self):
        with VerticalScroll(id="dialog", can_focus=False) as box:
            box.border_title = self.TITLE
            yield from self.content()
            yield Label("", id="error", markup=False)

    def fail(self, message):
        self.query_one("#error", Label).update(str(message))


class AddEntry(Dialog):
    BINDINGS = [Binding("up", "move(-1)"), Binding("down", "move(1)")]

    def __init__(self, store, tracker, day, selected=0):
        super().__init__()
        self.store, self.tracker, self.day, self.selected = store, tracker, day, selected
        self.TITLE = f"{tracker.name} · {fmt_day(day)}"

    def content(self):
        yield Static(id="choices")
        yield Input(placeholder="25, 1h or 1h30" if self.tracker.unit == "min" else self.tracker.unit)
        yield Label("↑↓ activity   enter save   esc cancel", classes="hint")

    def on_mount(self):
        self.action_move(0)
        self.query_one(Input).focus()

    def action_move(self, step):
        self.selected = (self.selected + step) % len(self.tracker.manual)
        text = Text()
        for i, a in enumerate(self.tracker.manual):
            on = i == self.selected
            text.append(f"{'›' if on else ' '} {a.name}\n", f"bold {PALETTE[self.tracker.color]}" if on else DIM)
        text.right_crop(1)
        self.query_one("#choices", Static).update(text)

    def on_input_submitted(self, event):
        activity = self.tracker.manual[self.selected]
        try:
            amount = parse_amount(event.value, self.tracker.unit)
        except TrackerError as e:
            return self.fail(e)
        self.store.add(activity, self.day, amount)
        self.dismiss(f"Logged {activity.name} {fmt(amount, self.tracker.unit)}")


class RemoveEntries(Dialog):
    BINDINGS = [Binding("x,delete", "remove", "Remove")]

    def __init__(self, store, tracker, day):
        super().__init__()
        self.store, self.tracker, self.day = store, tracker, day
        self.entries = store.entries_on(day, tracker)
        self.TITLE = f"Logged on {fmt_day(day)}"

    def content(self):
        yield OptionList(*(
            Option(Text(f"{'' if self.tracker else e.tracker + ' '}{e.activity}  {fmt(e.amount, e.unit)}"))
            for e in self.entries
        ))
        yield Label("x remove   esc close", classes="hint")

    def on_mount(self):
        self.query_one(OptionList).highlighted = 0

    def action_remove(self):
        options = self.query_one(OptionList)
        if options.highlighted is None:
            return
        entry = self.entries.pop(options.highlighted)
        self.store.delete_entry(entry.id)
        options.remove_option_at_index(options.highlighted)
        self.notify(f"Removed {entry.activity} {fmt(entry.amount, entry.unit)}", markup=False)
        if not self.entries:
            self.dismiss(None)


class Confirm(Dialog):
    def __init__(self, question, yes):
        super().__init__()
        self.question, self.yes = question, yes

    def content(self):
        yield Label(self.question, markup=False)
        with Horizontal(classes="buttons"):
            yield Button("Cancel", id="no")
            yield Button(self.yes, id="yes", variant="error")

    def on_button_pressed(self, event):
        self.dismiss(event.button.id == "yes")


class EditTracker(Dialog):
    """New tracker (tracker=None) or changes to one. Returns its id, or "deleted"."""

    BINDINGS = [Binding("ctrl+s", "save", "Save")]

    def __init__(self, store, tracker=None):
        super().__init__()
        self.store, self.tracker = store, tracker
        self.TITLE = f"Edit {tracker.name}" if tracker else "New tracker"

    def content(self):
        t = self.tracker
        used = {x.color for x in self.store.trackers()}
        color = t.color if t else next((c for c in COLORS if c not in used), COLORS[0])
        yield Label("Name")
        yield Input(t.name if t else "", placeholder="University", id="name")
        yield Label("Activities, separated by commas")
        yield Input(", ".join(a.name for a in t.manual) if t else "",
                    placeholder="study, projects, exercises", id="activities")
        with Horizontal(classes="fields"):
            with Vertical():
                yield Label("Unit (min, km, sessions…)")
                yield Input(t.unit if t else "min", id="unit")
            with Vertical():
                yield Label("Daily goal (optional)")
                yield Input(f"{t.goal:g}" if t and t.goal else "", placeholder="none", id="goal")
        yield Label("Color")
        yield Select([(Text(f"■ {c}", PALETTE[c]), c) for c in COLORS], value=color, allow_blank=False, id="color")
        yield Checkbox("Count Anki reviews", bool(t and t.anki), id="anki")
        yield Label("What o opens: a program, file or link (optional)")
        yield Input(t.open or "" if t else "", placeholder="none", id="open")
        with Horizontal(classes="buttons"):
            yield Button("Save", id="save", variant="primary")
            yield Button("Cancel", id="cancel")
            if t:
                yield Button("Delete…", id="delete", variant="error")
        yield Label("tab next field   ctrl+s save   esc cancel", classes="hint")

    def on_mount(self):
        self.query_one("#name").focus()

    def on_input_submitted(self):
        self.action_save()

    def action_save(self):
        value = {i.id: i.value.strip() for i in self.query(Input)}
        unit = value["unit"] or "min"
        try:
            tid = self.store.save_tracker(
                self.tracker, value["name"], value["activities"].split(","), unit,
                self.query_one("#color", Select).value,
                parse_amount(value["goal"], unit) if value["goal"] else None,
                self.query_one("#anki", Checkbox).value,
                value["open"] or None,
            )
        except TrackerError as e:
            return self.fail(e)
        self.dismiss(tid)

    def on_button_pressed(self, event):
        if event.button.id == "save":
            self.action_save()
        elif event.button.id == "cancel":
            self.dismiss(None)
        else:
            n = self.store.count_entries(self.tracker)
            self.app.push_screen(
                Confirm(f"Delete {self.tracker.name} and its {n} logged entries? This can't be undone.", "Delete"),
                self.delete,
            )

    def delete(self, sure):
        if sure:
            self.store.delete_tracker(self.tracker)
            self.dismiss("deleted")


class Decks(Dialog):
    BINDINGS = [Binding("enter", "save", "Save", priority=True)]

    def __init__(self, library, tracker):
        super().__init__()
        self.library, self.tracker = library, tracker
        self.TITLE = f"Anki decks that count for {tracker.name}"

    def content(self):
        excluded = self.tracker.anki.config.get("excluded", ())
        decks = sorted(self.library.anki.decks.items(), key=lambda d: d[1].casefold())
        yield SelectionList(*((Text(name), i, i not in excluded) for i, name in decks))
        yield Label("New decks count until you untick them.", classes="hint")
        yield Label("space tick   enter save   esc cancel", classes="hint")

    def action_save(self):
        chosen = set(self.query_one(SelectionList).selected)
        known = set(self.library.anki.decks)
        before = set(self.tracker.anki.config.get("excluded", ()))
        self.library.store.set_excluded_decks(self.tracker.anki, (known - chosen) | (before - known))
        self.dismiss("Decks saved")


# --- main screen ---


class Main(Screen):
    BINDINGS = [
        Binding("a", "add", "Add"),
        Binding("x", "remove", "Remove"),
        Binding("f", "filter(1)", "Filter"),
        Binding("c", "cards", "Cards/min"),
        Binding("tab", "tracker(1)", "Next tracker", priority=True),
        Binding("shift+tab", "tracker(-1)", show=False, priority=True),
        Binding("n", "new", "New"),
        Binding("e", "edit", "Edit"),
        Binding("d", "decks", "Decks"),
        Binding("t", "today", "Today"),
        Binding("o", "open", "Open"),
        Binding("q", "app.quit", "Quit"),
        Binding("left,h", "move(-7)", show=False),
        Binding("right,l", "move(7)", show=False),
        Binding("up,k", "move(-1)", show=False),
        Binding("down,j", "move(1)", show=False),
        Binding("left_square_bracket", "move(-364)", show=False),
        Binding("right_square_bracket", "move(364)", show=False),
    ]

    def __init__(self, library):
        super().__init__()
        self.library, self.store = library, library.store
        self.index = 0
        self.trackers = []
        self.blocks = []  # the All view's heatmaps, one per tracker
        self.filter = None  # position of the only activity shown
        self.cards = False
        self.day = self.today = library.today()

    def compose(self):
        yield Static(id="tabs")
        with VerticalScroll(can_focus=False):
            with Vertical(id="year", classes="panel"):
                yield Heatmap()
                yield Static(id="legend")
                yield Static(id="summary")
            with Horizontal(id="details"):
                yield Static(id="day", classes="panel")
                yield Static(id="week", classes="panel")
            with Container(id="overview"):
                yield Static(id="all-day", classes="panel")
        yield Footer()

    def on_mount(self):
        self.query_one(Heatmap).focus()
        self.reload()
        self.set_interval(5, self.poll)

    def poll(self):
        """Pick up new Anki reviews, command line entries and the day changing."""
        if self.library.refresh() or self.library.today() != self.today:
            self.reload()

    def reload(self, select=None):
        today = self.library.today()
        if self.day == self.today:
            self.day = today
        self.today = today
        on_all = self.tracker is None  # also when the app opens
        self.trackers = self.store.trackers()
        self.views = [self.library.view(t) for t in self.trackers]
        if len(self.trackers) > 1:
            self.views.append(self.library.all_view(self.trackers))
        if on_all:
            self.index = len(self.trackers)
        for i, t in enumerate(self.trackers):
            if t.id == select:
                self.index, self.filter = i, None
        self.index = max(0, min(self.index, len(self.views) - 1))
        self.draw()

    @property
    def tracker(self):
        """None in the All view, or when there are no trackers left."""
        return self.trackers[self.index] if self.index < len(self.trackers) else None

    def on_resize(self):
        if self.is_mounted and hasattr(self, "views"):
            self.call_after_refresh(self.draw)

    def draw(self):
        tabs = Text(" ")
        for i, v in enumerate(self.views):
            style = f"bold {BG} on {PALETTE[v.color]}" if i == self.index else DIM
            tabs.append(f" {v.name} ", style)
            tabs.append(" ")
        self.query_one("#tabs", Static).update(tabs)
        self.refresh_bindings()
        overview = bool(self.views) and self.tracker is None
        for selector, shown in (("#year", self.tracker), ("#details", self.tracker), ("#overview", overview)):
            panel = self.query_one(selector)
            if panel.display != bool(shown):
                panel.display = bool(shown)
                self.call_after_refresh(self.draw)  # again once its width is known
        if not self.views:
            self.query_one("#tabs", Static).update(Text(" No trackers yet: press n to create one", DIM))
            return

        full = self.views[self.index]
        if overview:
            return self.draw_overview(full)
        if self.filter is not None and self.filter >= len(full.series):
            self.filter = None
        view = full if self.filter is None else full.pick(self.filter)
        if self.cards and self.filter is not None and full.series[self.filter].cards:
            view = view.by_cards()
        totals = view.totals()
        colors = scale(view, totals, self.today)

        shown = "everything" if self.filter is None else view.name + (" cards" if view.unit == "cards" else "")
        self.query_one("#year").border_title = Text(f"{full.name} · {shown}")
        self.query_one("#year Heatmap", Heatmap).show(totals, colors, view.color, self.day, self.today)
        self.draw_legend(view, totals)
        self.draw_day(full, self.query_one("#day", Static))
        self.draw_week(view, totals)

    def draw_overview(self, full):
        """Every tracker's heatmap in its own block, then the day's split."""
        grid, day = self.query_one("#overview"), self.query_one("#all-day", Static)
        while len(self.blocks) < len(self.trackers):
            self.blocks.append(Heatmap(classes="panel block"))
            grid.mount(self.blocks[-1], before=day)
        while len(self.blocks) > len(self.trackers):
            self.blocks.pop().remove()
        columns = 2 if self.size.width >= 80 else 1
        grid.styles.grid_size_columns = columns
        day.styles.column_span = columns - len(self.trackers) % columns  # the rest of the last row

        for block, view in zip(self.blocks, self.views):
            totals = view.totals()
            amount = fmt(totals.get(self.day, 0), view.unit) + (f" of {fmt(view.goal, view.unit)}" if view.goal else "")
            block.border_title = Text(f"{view.name} · {amount}")
            block.border_subtitle = Text(self.week_and_streak(view, totals))
            block.show(totals, scale(view, totals, self.today), view.color, self.day, self.today)
        self.draw_day(full, day)
        day.border_subtitle = Text(self.week_and_streak(full, full.totals()))

    def week_and_streak(self, view, totals):
        monday = self.day - DAY * self.day.weekday()
        week = sum(totals.get(monday + DAY * i, 0) for i in range(7))
        streak = streaks(totals, self.today)[0]
        return f"week {fmt(week, view.unit)} · streak {streak} day{'' if streak == 1 else 's'}"

    def draw_legend(self, view, totals):
        text = Text(" " * Heatmap.LEFT + "less ", DIM)
        for level in range(6):
            text.append("■ ", shade(view.color, level))
        text.append("more")
        if view.goal:
            text.append(f"   goal {fmt(view.goal, view.unit)}")
        if (mean := average(totals, self.today)) is not None:
            text.append(f"   average day {fmt(mean, view.unit)}")
        self.query_one("#legend", Static).update(text)

        current, longest = streaks(totals, self.today)
        year = sum(v for d, v in totals.items() if d.year == self.day.year)
        text = Text(" " * Heatmap.LEFT)
        for label, value in (
            ("streak", f"{current} day{'' if current == 1 else 's'}"), ("longest", str(longest)),
            (str(self.day.year), fmt(year, view.unit)), ("total", fmt(sum(totals.values()), view.unit)),
        ):
            text.append(f"{label} ", DIM)
            text.append(f"{value}   ", f"bold {FG}")
        if self.library.anki.error and (self.tracker is None or self.tracker.anki):
            text.append(f"\n{' ' * Heatmap.LEFT}{self.library.anki.error}", PALETTE["red"])
        self.query_one("#summary", Static).update(text)

    def draw_day(self, view, panel):
        panel.border_title = "Today" if self.day == self.today else fmt_day(self.day, self.today)
        total = view.totals().get(self.day, 0)
        something = any(s.values.get(self.day) for s in view.series)
        text = Text(fmt(total, view.unit) if something else "Nothing", f"bold {FG}", no_wrap=True, overflow="ellipsis")
        if view.goal and total:
            text.append(f"  {total / view.goal:.0%} of {fmt(view.goal, view.unit)}", f"not bold {DIM}")
        names = max((len(s.name) for s in view.series), default=0)
        biggest = max((s.values.get(self.day, 0) for s in view.series if s.unit == view.unit), default=0)
        width = max(4, (panel.content_size.width or 40) - names - 22)
        for i, s in enumerate(view.series):
            value = s.values.get(self.day, 0)
            text.append(f"\n{'›' if i == self.filter else ' '} {s.name:<{names}} ", f"not bold {DIM}")
            text.append(f"{fmt(value, s.unit) if value else '–':>7} ", f"not bold {FG}")
            if s.unit == view.unit:
                text.append(bar(value, biggest, width), f"not bold {PALETTE[s.color]}")
            if n := s.cards.get(self.day):
                text.append(f" {fmt(n, 'cards')}", f"not bold {DIM}")
        if self.tracker is None and self.library.anki.error:
            text.append(f"\n{self.library.anki.error}", f"not bold {PALETTE['red']}")
        panel.update(text)

    def draw_week(self, view, totals):
        panel = self.query_one("#week", Static)
        monday = self.day - DAY * self.day.weekday()
        days = [monday + DAY * i for i in range(7)]
        values = [totals.get(d, 0) for d in days]
        this = monday == self.today - DAY * self.today.weekday()
        panel.border_title = "This week" if this else f"Week of {fmt_day(monday, self.today)}"
        width = max(4, (panel.content_size.width or 40) - 16)
        text = Text(fmt(sum(values), view.unit) if any(values) else "Nothing", f"bold {FG}", no_wrap=True)
        for d, value in zip(days, values):
            text.append(f"\n{d:%a} ", f"bold {FG}" if d == self.day else f"not bold {DIM}")
            text.append(bar(value, max(values), width), f"not bold {PALETTE[view.color]}")
            text.append(f" {fmt(value, view.unit)}" if value else "", f"not bold {DIM}")
        panel.update(text)

    # --- actions ---

    def done(self, message):
        self.library.refresh()
        self.reload()
        if isinstance(message, str):
            self.notify(message, markup=False)

    def on_heatmap_picked(self, event):
        self.day = event.day
        self.draw()

    def on_click(self, event):
        if event.widget and event.widget.id == "tabs":
            x = 1
            for i, v in enumerate(self.views):
                if x <= event.x < x + len(v.name) + 2:
                    self.index, self.filter = i, None
                    self.draw()
                x += len(v.name) + 3

    def action_move(self, days):
        self.day = min(self.today, self.day + DAY * days)
        self.draw()

    def action_today(self):
        self.day = self.today
        self.draw()

    def action_tracker(self, step):
        if self.views:
            self.index, self.filter = (self.index + step) % len(self.views), None
            self.draw()

    def action_filter(self, step):
        """Everything → first activity → … → last activity → everything."""
        if self.views and not self.tracker:
            return self.notify("Go to one tracker first (tab)")
        if self.views:
            options = [None, *range(len(self.views[self.index].series))]
            self.filter = options[(options.index(self.filter) + step) % len(options)]
            self.draw()

    def action_cards(self):
        if self.views and not self.tracker:
            return self.notify("Go to one tracker first (tab)")
        series = self.views[self.index].series if self.views else []
        if self.filter is not None and series[self.filter].cards:
            self.cards = not self.cards
        else:
            # Straight to Anki's own view, wherever we are.
            found = next((i for i, s in enumerate(series) if s.cards), None)
            if found is None:
                return self.notify("Only Anki has cards")
            self.filter, self.cards = found, True
        self.draw()

    def action_add(self):
        t = self.tracker
        if not t:
            return self.notify("Go to one tracker first (tab)" if self.views else "Create a tracker first (n)")
        if not t.manual:
            return self.notify("Everything here is counted automatically")
        selected = 0
        if self.filter is not None and t.activities[self.filter] in t.manual:
            selected = t.manual.index(t.activities[self.filter])
        self.app.push_screen(AddEntry(self.store, t, self.day, selected), self.done)

    def action_remove(self):
        if not self.store.entries_on(self.day, self.tracker):
            return self.notify("Nothing logged by hand on this day")
        self.app.push_screen(RemoveEntries(self.store, self.tracker, self.day), self.done)

    def check_action(self, action, parameters):
        """Only offer o where there is something to open."""
        return action != "open" or bool(hasattr(self, "views") and self.tracker and self.tracker.open)

    def action_open(self):
        name = self.tracker.name
        try:
            process, errors = start(self.tracker.open)
        except (OSError, ValueError) as e:
            return self.notify(f"Couldn't open it: {e}. Press e to change it.", severity="error", markup=False)
        self.notify(f"Opening {name}…", markup=False)

        def check():
            if process.poll():
                errors.seek(0)
                lines = errors.read().decode(errors="replace").strip().splitlines()
                self.notify(lines[-1] if lines else "It closed with an error", severity="error", markup=False)
            errors.close()

        self.set_timer(2.5, check)

    def action_new(self):
        self.app.push_screen(EditTracker(self.store), self.edited)

    def action_edit(self):
        if self.tracker:
            self.app.push_screen(EditTracker(self.store, self.tracker), self.edited)

    def edited(self, result):
        had_anki = {t.id for t in self.trackers if t.anki}
        self.reload(select=result)
        if result == "deleted":
            self.notify("Tracker deleted")
        elif result and self.tracker.anki and result not in had_anki:
            self.action_decks()

    def action_decks(self):
        if not self.tracker or not self.tracker.anki:
            return self.notify("This tracker doesn't use Anki")
        if not self.library.anki.decks:
            return self.notify(self.library.anki.error or "Anki has no decks", markup=False)
        self.app.push_screen(Decks(self.library, self.tracker), self.done)


class TrackerApp(App):
    ENABLE_COMMAND_PALETTE = False
    CSS = """
    #tabs { height: 1; margin: 1 1 0 1; }
    .panel { border: round $panel; border-title-color: $foreground;
             border-subtitle-color: $foreground 70%; padding: 0 1; }
    #year { height: auto; max-width: 117; }
    #legend { margin-top: 1; height: auto; }
    #summary { height: auto; }
    #details { height: auto; max-width: 117; }
    #day, #week { width: 1fr; height: 10; }
    #day { height: auto; min-height: 10; }
    #overview { layout: grid; grid-size: 2; grid-rows: auto; height: auto; max-width: 234; }
    #overview .block { height: 10; }
    #all-day { height: auto; min-height: 10; }
    Dialog { align: center middle; background: $background 60%; }
    #dialog { width: 64; max-width: 95%; height: auto; max-height: 95%; border: round $primary;
              padding: 1 2; background: $background; }
    #dialog Input { margin-bottom: 1; }
    #dialog Select { margin-bottom: 1; }
    #dialog OptionList, #dialog SelectionList { height: auto; max-height: 16; }
    #choices { height: auto; margin-bottom: 1; }
    .fields { height: auto; }
    .fields Vertical { height: auto; }
    .buttons { height: auto; margin-top: 1; }
    .buttons Button { margin-right: 2; }
    .hint { color: $text-muted; }
    #error { color: $error; height: auto; width: 100%; }
    """

    def __init__(self, library):
        super().__init__()
        self.library = library
        self.register_theme(Theme(
            name="stylix", dark=Color.parse(BG).brightness < 0.5, primary=PALETTE["blue"], secondary=PALETTE["purple"],
            accent=PALETTE["orange"], success=PALETTE["green"], warning=PALETTE["yellow"], error=PALETTE["red"],
            foreground=FG, background=BG, surface=BG, panel=RAISED,
        ))
        self.theme = "stylix"

    def on_mount(self):
        self.push_screen(Main(self.library))
