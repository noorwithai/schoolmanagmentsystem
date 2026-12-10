"""Urdu (Arabic-script) text for ReportLab PDFs.

ReportLab draws characters one by one, left to right, without joining letters. This module
does the two missing steps for Urdu:

1. *Shaping* - each letter is replaced by its contextual form (isolated / final / initial /
   medial) from the Unicode presentation-form blocks, with the lam-alef ligature.
2. *Reordering* - each line is laid out right to left, while runs of digits or Latin text keep
   their left-to-right order.

Lines are broken in logical order first, then each line is shaped and reordered, so wrapping
is correct. The glyphs come from a system font that has the presentation forms (Arial on
Windows; DejaVu Sans on Linux). The result is Naskh-style Urdu, not Nastaliq calligraphy.
"""
from __future__ import annotations

import os
import re
from functools import lru_cache

from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Flowable

# letter: (isolated, final, initial, medial); right-joining letters have no initial/medial
_FORMS: dict[str, tuple[str, ...]] = {
    "\u0621": ("\uFE80",),
    "\u0622": ("\uFE81", "\uFE82"), "\u0623": ("\uFE83", "\uFE84"), "\u0624": ("\uFE85", "\uFE86"),
    "\u0625": ("\uFE87", "\uFE88"), "\u0626": ("\uFE89", "\uFE8A", "\uFE8B", "\uFE8C"),
    "\u0627": ("\uFE8D", "\uFE8E"), "\u0628": ("\uFE8F", "\uFE90", "\uFE91", "\uFE92"),
    "\u0629": ("\uFE93", "\uFE94"), "\u062A": ("\uFE95", "\uFE96", "\uFE97", "\uFE98"),
    "\u062B": ("\uFE99", "\uFE9A", "\uFE9B", "\uFE9C"), "\u062C": ("\uFE9D", "\uFE9E", "\uFE9F", "\uFEA0"),
    "\u062D": ("\uFEA1", "\uFEA2", "\uFEA3", "\uFEA4"), "\u062E": ("\uFEA5", "\uFEA6", "\uFEA7", "\uFEA8"),
    "\u062F": ("\uFEA9", "\uFEAA"), "\u0630": ("\uFEAB", "\uFEAC"), "\u0631": ("\uFEAD", "\uFEAE"),
    "\u0632": ("\uFEAF", "\uFEB0"), "\u0633": ("\uFEB1", "\uFEB2", "\uFEB3", "\uFEB4"),
    "\u0634": ("\uFEB5", "\uFEB6", "\uFEB7", "\uFEB8"), "\u0635": ("\uFEB9", "\uFEBA", "\uFEBB", "\uFEBC"),
    "\u0636": ("\uFEBD", "\uFEBE", "\uFEBF", "\uFEC0"), "\u0637": ("\uFEC1", "\uFEC2", "\uFEC3", "\uFEC4"),
    "\u0638": ("\uFEC5", "\uFEC6", "\uFEC7", "\uFEC8"), "\u0639": ("\uFEC9", "\uFECA", "\uFECB", "\uFECC"),
    "\u063A": ("\uFECD", "\uFECE", "\uFECF", "\uFED0"), "\u0641": ("\uFED1", "\uFED2", "\uFED3", "\uFED4"),
    "\u0642": ("\uFED5", "\uFED6", "\uFED7", "\uFED8"), "\u0643": ("\uFED9", "\uFEDA", "\uFEDB", "\uFEDC"),
    "\u0644": ("\uFEDD", "\uFEDE", "\uFEDF", "\uFEE0"), "\u0645": ("\uFEE1", "\uFEE2", "\uFEE3", "\uFEE4"),
    "\u0646": ("\uFEE5", "\uFEE6", "\uFEE7", "\uFEE8"), "\u0647": ("\uFEE9", "\uFEEA", "\uFEEB", "\uFEEC"),
    "\u0648": ("\uFEED", "\uFEEE"), "\u0649": ("\uFEEF", "\uFEF0"),
    "\u064A": ("\uFEF1", "\uFEF2", "\uFEF3", "\uFEF4"),
    # Urdu letters
    "\u0679": ("\uFB66", "\uFB67", "\uFB68", "\uFB69"),  # ٹ
    "\u067E": ("\uFB56", "\uFB57", "\uFB58", "\uFB59"),  # پ
    "\u0686": ("\uFB7A", "\uFB7B", "\uFB7C", "\uFB7D"),  # چ
    "\u0688": ("\uFB88", "\uFB89"),  # ڈ
    "\u0691": ("\uFB8C", "\uFB8D"),  # ڑ
    "\u0698": ("\uFB8A", "\uFB8B"),  # ژ
    "\u06A9": ("\uFB8E", "\uFB8F", "\uFB90", "\uFB91"),  # ک
    "\u06AF": ("\uFB92", "\uFB93", "\uFB94", "\uFB95"),  # گ
    "\u06BA": ("\uFB9E", "\uFB9F", "\uFEE7", "\uFEE8"),  # ں (joins like noon inside a word)
    "\u06BE": ("\uFBAA", "\uFBAB", "\uFBAC", "\uFBAD"),  # ھ
    "\u06C1": ("\uFBA6", "\uFBA7", "\uFBA8", "\uFBA9"),  # ہ
    "\u06C2": ("\uFBA4", "\uFBA5"),  # ۂ
    "\u06CC": ("\uFBFC", "\uFBFD", "\uFBFE", "\uFBFF"),  # ی
    "\u06D2": ("\uFBAE", "\uFBAF"),  # ے
    "\u06D3": ("\uFBB0", "\uFBB1"),  # ۓ
}
_LAM_ALEF = {"\u0627": ("\uFEFB", "\uFEFC"), "\u0622": ("\uFEF5", "\uFEF6"),
             "\u0623": ("\uFEF7", "\uFEF8"), "\u0625": ("\uFEF9", "\uFEFA")}
_MARKS = re.compile("[\u0610-\u061A\u064B-\u065F\u0670\u06D6-\u06ED]")  # vowel marks: dropped
_MIRROR = str.maketrans("()[]{}<>«»", ")(][}{><»«")


def is_rtl_char(ch: str) -> bool:
    o = ord(ch)
    return (0x0600 <= o <= 0x06FF and not 0x06F0 <= o <= 0x06F9 and not 0x0660 <= o <= 0x0669) \
        or 0xFB50 <= o <= 0xFDFF or 0xFE70 <= o <= 0xFEFF


def has_urdu(text: str | None) -> bool:
    return bool(text) and any(is_rtl_char(c) for c in text)


def _joins_forward(ch: str) -> bool:
    """Letter connects to the letter after it (dual-joining)."""
    return len(_FORMS.get(ch, ())) == 4


def _joins_back(ch: str) -> bool:
    """Letter can connect to the letter before it (all but hamza)."""
    return len(_FORMS.get(ch, ())) >= 2


def shape(text: str) -> str:
    """Contextual forms in logical order (no reordering)."""
    s = _MARKS.sub("", text)
    out: list[str] = []
    i = 0
    while i < len(s):
        ch = s[i]
        forms = _FORMS.get(ch)
        if not forms:
            out.append(ch)
            i += 1
            continue
        joins_prev = i > 0 and _joins_forward(s[i - 1]) and _joins_back(ch)
        if ch == "ل" and i + 1 < len(s) and s[i + 1] in _LAM_ALEF:  # lam-alef ligature
            out.append(_LAM_ALEF[s[i + 1]][1 if joins_prev else 0])
            i += 2
            continue
        joins_next = _joins_forward(ch) and i + 1 < len(s) and _joins_back(s[i + 1])
        if joins_prev and joins_next:
            out.append(forms[3])
        elif joins_prev:
            out.append(forms[1])
        elif joins_next:
            out.append(forms[2])
        else:
            out.append(forms[0])
        i += 1
    return "".join(out)


def visual(text: str) -> str:
    """Shape and reorder one line for left-to-right drawing (paragraph direction: right to left)."""
    shaped = shape(text)
    runs: list[tuple[str, str]] = []  # (direction, text)
    for ch in shaped:
        d = "r" if is_rtl_char(ch) else ("l" if ch.isalnum() else "n")
        if runs and runs[-1][0] == d:
            runs[-1] = (d, runs[-1][1] + ch)
        else:
            runs.append((d, ch))
    # neutrals between two LTR runs stay LTR; everything else follows the paragraph (RTL)
    resolved: list[tuple[str, str]] = []
    for i, (d, t) in enumerate(runs):
        if d == "n":
            before = next((r[0] for r in reversed(runs[:i]) if r[0] != "n"), "r")
            after = next((r[0] for r in runs[i + 1:] if r[0] != "n"), "r")
            d = "l" if before == after == "l" else "r"
        if resolved and resolved[-1][0] == d:
            resolved[-1] = (d, resolved[-1][1] + t)
        else:
            resolved.append((d, t))
    return "".join(t[::-1].translate(_MIRROR) if d == "r" else t for d, t in reversed(resolved))


_FONT_CANDIDATES = (
    os.environ.get("SMS_URDU_FONT", ""),
    r"C:\Windows\Fonts\arial.ttf",
    r"C:\Windows\Fonts\tahoma.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/dejavu/DejaVuSans.ttf",
)


@lru_cache(maxsize=1)
def urdu_font() -> str | None:
    """Register and return a font name with Urdu glyphs, or None when none is installed."""
    for path in _FONT_CANDIDATES:
        if path and os.path.exists(path):
            try:
                pdfmetrics.registerFont(TTFont("UrduText", path))
                return "UrduText"
            except Exception:  # noqa: BLE001 - try the next font
                continue
    return None


def wrap_lines(text: str, font: str, size: float, width: float) -> list[str]:
    """Break text into lines (logical order) that fit `width` once shaped."""
    lines: list[str] = []
    for para in (text or "").splitlines() or [""]:
        words = para.split()
        line = ""
        for w in words:
            trial = f"{line} {w}" if line else w
            if line and pdfmetrics.stringWidth(shape(trial), font, size) > width:
                lines.append(line)
                line = w
            else:
                line = trial
        lines.append(line)
    return lines


class UrduParagraph(Flowable):
    """Right-aligned, right-to-left paragraph. Falls back to a note if no Urdu font exists."""

    def __init__(self, text: str, size: float = 11, leading: float | None = None, color=None):
        super().__init__()
        self.text, self.size = text or "", size
        self.leading = leading or size * 1.6
        self.color = color
        self.font = urdu_font()
        self._lines: list[str] = []

    def wrap(self, avail_width, avail_height):
        self.width = avail_width
        if self.font is None:
            self._lines = ["[Urdu text: install a font with Urdu letters, e.g. Arial, to print it]"]
        else:
            self._lines = [visual(x) for x in wrap_lines(self.text, self.font, self.size, avail_width)]
        self.height = self.leading * len(self._lines)
        return self.width, self.height

    def draw(self):
        c = self.canv
        if self.color is not None:
            c.setFillColor(self.color)
        y = self.height - self.size
        for line in self._lines:
            if self.font is None:
                c.setFont("Helvetica-Oblique", 8)
                c.drawString(0, y, line)
            else:
                c.setFont(self.font, self.size)
                c.drawRightString(self.width, y, line)
            y -= self.leading
