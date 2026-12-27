"""Logs the time you spend in the `tracker` program: German > Video or Genders."""

import json
import subprocess
import time
from datetime import datetime, timedelta

from .paths import GermanError, data

TRACKER = "german"
SHORTEST = 60  # seconds; less than this is only having a look


def path(activity="video"):
    """Time waits here until it's logged; the player writes its own (player.lua)."""
    return data() / ("watched.json" if activity == "video" else f"time-{activity}.json")


def add(seconds, activity):
    file = path(activity)
    try:
        seconds += float(json.loads(file.read_text())["seconds"])
    except (OSError, ValueError, KeyError, TypeError):
        pass
    file.write_text(json.dumps({"seconds": seconds, "at": time.time()}))


def day(moment):
    # Like Anki and tracker, a day lasts until 4 in the morning.
    return (datetime.fromtimestamp(moment) - timedelta(hours=4)).date()


def log(activity="video"):
    """Hands the time to tracker. Returns what to tell the user, if anything.

    If that fails the time stays there for the next attempt.
    """
    file = path(activity)
    try:
        spent = json.loads(file.read_text())
        seconds, at = float(spent["seconds"]), float(spent["at"])
    except FileNotFoundError:
        return ""
    except (ValueError, KeyError, TypeError):
        file.unlink()
        return ""
    if seconds >= SHORTEST:
        command = ["tracker", TRACKER, activity, f"{seconds / 60:.1f}"]
        if day(at) != day(time.time()):
            command += ["-d", day(at).isoformat()]
        try:
            done = subprocess.run(command, capture_output=True, text=True, timeout=20)
        except (OSError, subprocess.TimeoutExpired) as e:
            raise GermanError(f"Your time isn't in tracker yet: {e}") from e
        if done.returncode:
            raise GermanError(f"Your time isn't in tracker yet. {done.stderr.strip()}")
    file.unlink()
    return f"{seconds / 60:.0f} min logged in tracker." if seconds >= SHORTEST else ""
