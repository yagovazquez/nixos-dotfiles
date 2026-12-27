from textual.color import Color
from textual.theme import Theme

from .session import COLORS


def stylix():
    return Theme(
        name="stylix", dark=Color.parse(COLORS["bg"]).brightness < 0.5, primary=COLORS["blue"],
        secondary=COLORS["purple"], accent=COLORS["orange"], success=COLORS["green"], warning=COLORS["yellow"],
        error=COLORS["red"], foreground=COLORS["fg"], background=COLORS["bg"], surface=COLORS["bg"],
        panel=COLORS["raised"],
    )
