import os
from pathlib import Path


def _base(variable, default):
    path = Path(os.environ.get(variable) or Path.home() / default) / "german"
    path.mkdir(parents=True, exist_ok=True)
    return path


def data():
    """Your saved words, waiting cards and the dictionary."""
    return _base("XDG_DATA_HOME", ".local/share")


def cache():
    """Downloaded videos; safe to delete."""
    return _base("XDG_CACHE_HOME", ".cache")


class GermanError(Exception):
    """Something to tell the user, without a traceback."""
