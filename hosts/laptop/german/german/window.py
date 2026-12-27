"""Puts the app's own window away while a video plays (Hyprland)."""

import json
import os
import subprocess
from contextlib import contextmanager

WINDOW = "class:^(german)$"


def _hyprctl(*args):
    try:
        return subprocess.run(["hyprctl", *args], capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""


def _move(workspace, follow):
    _hyprctl("dispatch", f"hl.dsp.window.move({{ window = '{WINDOW}', workspace = '{workspace}', follow = {follow} }})")


@contextmanager
def hidden():
    """The window comes back afterwards, on the workspace you're on by then.

    Only for the window that german-window opened, never for a terminal where
    you typed `german` yourself.
    """
    if not os.environ.get("GERMAN_WINDOW"):
        yield
        return
    _move("special:german", "false")
    try:
        yield
    finally:
        try:
            here = json.loads(_hyprctl("activeworkspace", "-j"))
            workspace = str(here["id"]) if here["id"] > 0 else f"name:{here['name']}"
        except (ValueError, KeyError):
            workspace = "1"  # anywhere is better than lost
        _move(workspace, "true")
        _hyprctl("dispatch", f"hl.dsp.focus({{ window = '{WINDOW}' }})")
