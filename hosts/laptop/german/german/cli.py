import argparse
import json
import sys

from . import anki
from .paths import GermanError
from .store import Store

HELP = """\
  german             open the app
  german LINK        open a YouTube video in German
  german look WORD   look a word up in the dictionary
  german sync        send the saved words to Anki (it has to be open)
  german setup       download the dictionary again
"""


def answer(state, message):
    print(json.dumps({"state": state, "message": message}))


def from_player(action, args):
    """What the player asks for; it reads one line of JSON back."""
    store = Store()
    try:
        if action == "_save":
            from . import session

            file, line, word, entry, gloss = args[0], *map(int, args[1:])
            session.make_card(store, file, line, word, entry, gloss)
            answer("saved", f"Saved · {len(store.waiting())} new for Anki")
        elif action == "_unsave":
            if store.remove_card(args[0]):
                answer("new", "Removed")
            else:
                answer("saved", "It's already in Anki; delete it there")
        elif action == "_know":
            store.set_known(args[0])
            answer("known", "Marked as known")
        elif action == "_unknow":
            store.set_known(args[0], False)
            answer("new", "Marked as new")
        elif action == "_watched":
            data = json.loads(open(args[0]).read())
            store.set_watched(data["id"], data["title"], data["duration"])
    except GermanError as e:
        answer("", str(e))
    finally:
        store.close()


def run(argv):
    if argv and argv[0].startswith("_"):
        return from_player(argv[0], argv[1:])
    if argv and argv[0] == "look":
        from .look import look

        return print(look(" ".join(argv[1:])))
    parser = argparse.ArgumentParser(
        prog="german", usage="german [LINK | look WORD | sync | setup]", epilog=HELP,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("what", nargs="?", help=argparse.SUPPRESS)
    what = parser.parse_args(argv).what
    if what == "sync":
        store = Store()
        try:
            print(f"{anki.sync(store)} words sent to Anki.")
        finally:
            store.close()
    elif what == "setup":
        from . import dictionary

        dictionary.install(lambda step, done: print(f"\r{step}: {done:4.0%} ", end="", flush=True))
        print("\nDone.")
    else:
        from .app import GermanApp
        from .youtube import Video, video_id

        if what and not video_id(what):
            raise GermanError(f"“{what}” isn't a YouTube link.")
        GermanApp(Video(video_id(what), what) if what else None).run()


def main():
    try:
        run(sys.argv[1:])
    except GermanError as e:
        sys.exit(str(e))
    except KeyboardInterrupt:
        sys.exit(130)
