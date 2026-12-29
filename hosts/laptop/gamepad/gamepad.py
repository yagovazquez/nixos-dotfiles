"""Play the German quizzes and answer Anki cards with a game controller.

Each button sends a key to the focused window, if it is one of PROFILES;
anywhere else the controller is left alone. Hyprland delivers the key, so this
needs no root and no virtual keyboard. Buttons are named by where they are:
south ✕, east ○, west □, north △.
"""

import json
import os
import re
import selectors
import socket
import sys

import pyudev
from evdev import InputDevice, ecodes as e

DPAD = {"left": "left", "right": "right", "up": "up", "down": "down"}
QUIZ = DPAD | {"south": "Return", "east": "Escape"}

# (class, title): {button: key}. A key may carry modifiers: "SHIFT+Tab".
PROFILES = [
    # The D-pad answers: ← die, ↓ das, → der.
    (r"artikel", r"", QUIZ | {"west": "space", "options": "space", "north": "r", "share": "x"}),
    # ↑ ↓ choose, ✕ answers and goes on; ← → walk through the words.
    (r"luecken", r"", QUIZ | {"west": "s", "north": "m", "l1": "SHIFT+Tab", "r1": "Tab", "share": "x"}),
    # Only the main window: Add and Browse would get text, and Anki's questions
    # (titled just "Anki") an answer.
    # ✕ shows the answer and then means Good; ○ Again, □ Hard, △ Easy.
    (r"anki", r".* - Anki", DPAD | {
        "south": "space", "east": "1", "west": "2", "north": "4",
        "l1": "CTRL+z", "r1": "r", "options": "s",
    }),
]

BUTTONS = {
    e.BTN_SOUTH: "south", e.BTN_EAST: "east", e.BTN_WEST: "west", e.BTN_NORTH: "north",
    e.BTN_TL: "l1", e.BTN_TR: "r1", e.BTN_SELECT: "share", e.BTN_START: "options",
}
HATS = {
    (e.ABS_HAT0X, -1): "left", (e.ABS_HAT0X, 1): "right",
    (e.ABS_HAT0Y, -1): "up", (e.ABS_HAT0Y, 1): "down",
}


def hyprland(command):
    path = f"{os.environ['XDG_RUNTIME_DIR']}/hypr/{os.environ['HYPRLAND_INSTANCE_SIGNATURE']}/.socket.sock"
    with socket.socket(socket.AF_UNIX) as s:
        s.settimeout(2)
        s.connect(path)
        s.sendall(command.encode())
        return b"".join(iter(lambda: s.recv(65536), b"")).decode()


def key_for(window, button):
    for class_, title, keys in PROFILES:
        if re.fullmatch(class_, window.get("class", "")) and (not title or re.fullmatch(title, window.get("title", ""))):
            return keys.get(button)
    return None


def press(button):
    window = json.loads(hyprland("j/activewindow"))
    if key := key_for(window, button):
        mods, _, name = key.rpartition("+")
        reply = hyprland(
            f"dispatch hl.dsp.send_shortcut({{ mods = '{mods}', key = '{name}', window = 'address:{window['address']}' }})"
        )
        if reply.strip() != "ok":
            print(f"{key}: {reply}", file=sys.stderr)


def button_of(event):
    if event.type == e.EV_KEY and event.value == 1:
        return BUTTONS.get(event.code)
    if event.type == e.EV_ABS:
        return HATS.get((event.code, event.value))
    return None


def open_pad(path):
    """The device, or None if it isn't a controller (its touchpad is another device)."""
    try:
        device = InputDevice(path)
    except OSError:
        return None
    able = device.capabilities(absinfo=False)
    if e.BTN_SOUTH in able.get(e.EV_KEY, []) and e.ABS_HAT0X in able.get(e.EV_ABS, []):
        print(f"Using {device.name}", flush=True)
        return device
    device.close()
    return None


def main():
    context, selector = pyudev.Context(), selectors.DefaultSelector()
    monitor = pyudev.Monitor.from_netlink(context)
    monitor.filter_by("input")
    monitor.start()  # before looking at what's there, so nothing slips between
    selector.register(monitor, selectors.EVENT_READ)
    paths = [d.device_node for d in context.list_devices(subsystem="input")]

    def add(path):
        opened = {key.fileobj.path for key in selector.get_map().values() if key.fileobj is not monitor}
        if path and path.startswith("/dev/input/event") and path not in opened and (pad := open_pad(path)):
            selector.register(pad, selectors.EVENT_READ)

    for path in paths:
        add(path)
    while True:
        for ready, _ in selector.select():
            source = ready.fileobj
            if source is monitor:
                change = monitor.poll(0)
                if change and change.action == "add":
                    add(change.device_node)
                continue
            try:
                buttons = [b for event in source.read() if (b := button_of(event))]
            except OSError:  # switched off
                selector.unregister(source)
                source.close()
                continue
            for button in buttons:
                try:
                    press(button)
                except (OSError, ValueError) as error:
                    print(f"Hyprland: {error}", file=sys.stderr)


if __name__ == "__main__":
    main()
