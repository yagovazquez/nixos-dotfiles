"""Lists, captions and downloads, all through yt-dlp."""

import json
import re
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass

from .paths import GermanError, cache

CHANNEL = "https://www.youtube.com/@EasyGerman/videos"
KEEP = 4  # downloaded videos; older ones are deleted
FORMAT = "bv*[height<=1080][vcodec^=avc1]+ba[ext=m4a]/bv*[height<=1080]+ba/b"


@dataclass
class Video:
    id: str
    title: str
    duration: int = 0

    @property
    def url(self):
        return f"https://www.youtube.com/watch?v={self.id}"

    @property
    def folder(self):
        return cache() / self.id

    @property
    def file(self):
        return self.folder / "video.mkv"


def _run(*args):
    try:
        done = subprocess.run(["yt-dlp", "--no-warnings", *args], capture_output=True, text=True, timeout=120)
    except subprocess.TimeoutExpired as e:
        raise GermanError("YouTube is taking too long. Try again.") from e
    if done.returncode:
        raise GermanError(_reason(done.stderr))
    return done.stdout


def _reason(errors):
    if re.search(r"resolve|Network is unreachable|timed out", errors):
        return "No internet connection."
    if "429" in errors:
        return "YouTube is refusing requests for now. Try again in a few minutes."
    last = [line for line in errors.splitlines() if line.startswith("ERROR")][-1:]
    return last[0] if last else "yt-dlp failed."


def video_id(text):
    """From a link or a bare id; None if it's neither."""
    found = re.search(r"(?:v=|youtu\.be/|shorts/|live/|embed/)([\w-]{11})(?![\w-])", text) or re.fullmatch(
        r"([\w-]{11})", text.strip()
    )
    return found.group(1) if found else None


def latest(count=40):
    """The newest Easy German videos. Remembers the last list for offline use."""
    remembered = cache() / "latest.json"
    try:
        out = _run("--flat-playlist", "--playlist-end", str(count), "--print", "%(.{id,title,duration})j", CHANNEL)
        rows = [json.loads(line) for line in out.splitlines()]
        remembered.write_text(json.dumps(rows))
    except GermanError:
        if not remembered.exists():
            raise
        rows = json.loads(remembered.read_text())
    return [Video(r["id"], r["title"], int(r.get("duration") or 0)) for r in rows]


def captions(video):
    """German captions: hand-made if there are any, else YouTube's automatic ones."""
    video.folder.mkdir(parents=True, exist_ok=True)
    remembered = video.folder / "captions.json"
    if not remembered.exists():
        info = json.loads(_run("--skip-download", "--dump-json", video.url))
        (video.folder / "info.json").write_text(
            json.dumps({"id": video.id, "title": info["title"], "duration": info.get("duration")})
        )
        made = [code for code in info.get("subtitles") or {} if re.match(r"de\b", code)]
        automatic = [code for code in ("de-orig", "de") if code in (info.get("automatic_captions") or {})]
        if not made and "de-orig" not in automatic and info.get("language") not in (None, "de", "de-DE"):
            raise GermanError("This video isn't in German.")
        if not made and not automatic:
            raise GermanError("This video has no German captions.")
        _run(
            "--skip-download", "--write-subs" if made else "--write-auto-subs", "--sub-langs", (made or automatic)[0],
            "--sub-format", "json3", "-o", str(video.folder / "subs.%(ext)s"), video.url,
        )
        found = next(video.folder.glob("subs*.json3"), None)
        if not found:
            raise GermanError("YouTube didn't send the captions. Try again.")
        found.replace(remembered)
    info = video.folder / "info.json"
    if info.exists():
        saved = json.loads(info.read_text())
        video.title, video.duration = saved["title"], int(saved["duration"] or 0)
    return json.loads(remembered.read_text())


class Stopped(GermanError):
    """The download was stopped on purpose."""


class Download:
    """Downloads a video, unless it's already here, and tidies up old ones."""

    TRIES = 3  # YouTube drops downloads now and then; each try continues the last one
    PAUSE = 3  # seconds before trying again
    SILENCE = 60  # seconds without news before a try counts as stuck

    def __init__(self, video, progress=lambda done, detail: None):
        self.video, self.progress = video, progress
        self.process, self.stopped = None, False

    def stop(self):
        self.stopped = True
        if self.process and self.process.poll() is None:
            self.process.terminate()

    def run(self):
        if self.video.file.exists():
            return self.video.file
        self.video.folder.mkdir(parents=True, exist_ok=True)
        for attempt in range(1, self.TRIES + 1):
            try:
                self._try()
                break
            except Stopped:
                raise
            except GermanError:
                if attempt == self.TRIES:
                    raise
                self.progress(0, f"It was interrupted; trying again ({attempt + 1} of {self.TRIES})")
                time.sleep(self.PAUSE * attempt)
        tidy(self.video)
        return self.video.file

    def _try(self):
        if self.stopped:
            raise Stopped
        self.process = process = subprocess.Popen(
            ["yt-dlp", "--no-warnings", "--newline", "--progress", "-q", "-N", "4", "-f", FORMAT,
             "--merge-output-format", "mkv", "--socket-timeout", "20", "--progress-template",
             "download:%(progress.downloaded_bytes)s/%(progress.total_bytes,progress.total_bytes_estimate)s"
             "/%(progress.speed)s",
             "-o", str(self.video.folder / "video.%(ext)s"), self.video.url],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, start_new_session=True,
        )
        stuck = threading.Event()

        def give_up():
            stuck.set()
            process.terminate()

        other = []
        watchdog = threading.Timer(self.SILENCE, give_up)
        watchdog.start()
        try:
            for line in process.stdout:
                watchdog.cancel()
                watchdog = threading.Timer(self.SILENCE, give_up)
                watchdog.start()
                if found := re.fullmatch(r"(\d+)/([\d.]+)/([\d.]+|NA|None)\s*", line):
                    done, total = int(found[1]), max(1, float(found[2]))
                    self.progress(min(1, done / total), _detail(done, total, found[3]))
                else:
                    other.append(line)
            process.wait()
        finally:
            watchdog.cancel()
        if self.stopped:
            raise Stopped
        if stuck.is_set():
            raise GermanError("YouTube stopped sending the video.")
        if process.returncode:
            raise GermanError(_reason("".join(other)))
        if not self.video.file.exists():
            raise GermanError("The download finished without a video.")


def _detail(done, total, speed):
    text = f"{done / 1e6:.0f} of {total / 1e6:.0f} MB"
    try:
        left = (total - done) / float(speed)
    except (ValueError, ZeroDivisionError):
        return text
    return f"{text} · {f'{left / 60:.0f} min' if left >= 90 else f'{left:.0f} s'} left"


def tidy(current):
    folders = [f for f in cache().iterdir() if f.is_dir() and (f / "video.mkv").exists() and f != current.folder]
    folders.sort(key=lambda f: f.stat().st_mtime, reverse=True)
    for old in folders[KEEP - 1:]:
        shutil.rmtree(old, ignore_errors=True)
