"""Build an ASS subtitle file from caption phrases.

This powers the FAST caption path: instead of compositing every frame in Python
with MoviePy (slow, CPU-bound), we hand a single `.ass` file to ffmpeg's
`subtitles` filter, which renders captions in C and lets the H.264 encode run on
the GPU (h264_nvenc). libass shapes + bidi-orders Arabic itself, so we pass the
raw text (NO arabic_reshaper here — that would double-process it).

The three styles mirror `captions.STYLES` (card fill / border / text colour) as an
opaque caption box in the lower third.
"""
from __future__ import annotations

import re
from typing import Dict, List, Tuple

# (card_fill_rgba, border_rgba, text_rgba) — kept in sync with captions.STYLES.
_STYLES = {
    "modern_dark": ((30, 41, 59, 220), (99, 102, 241, 255), (255, 255, 255, 255)),
    "bold_yellow": ((15, 15, 15, 230), (250, 204, 21, 255), (250, 204, 21, 255)),
    "clean_white": ((255, 255, 255, 235), (226, 232, 240, 255), (15, 23, 42, 255)),
}

# Highlight colour for the word being spoken (karaoke sweep). Chosen for contrast
# against each style's box so the active word pops like a pro caption.
_HIGHLIGHT = {
    "modern_dark": (250, 204, 21, 255),   # amber on dark navy
    "bold_yellow": (255, 255, 255, 255),  # white sweeps over yellow
    "clean_white": (37, 99, 235, 255),    # blue on white
}


def _ass_color(rgba: Tuple[int, int, int, int]) -> str:
    """RGBA (alpha 255=opaque) -> ASS &HAABBGGRR (alpha 00=opaque, inverted)."""
    r, g, b, a = rgba
    aa = 255 - int(a)
    return f"&H{aa:02X}{int(b):02X}{int(g):02X}{int(r):02X}"


def _ass_time(t: float) -> str:
    """Seconds -> ASS H:MM:SS.cc (centiseconds)."""
    if t < 0:
        t = 0.0
    cs = int(round(t * 100))
    h, cs = divmod(cs, 360000)
    m, cs = divmod(cs, 6000)
    s, cs = divmod(cs, 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def _clean_text(text: str) -> str:
    """Neutralise ASS control chars so caption text can't inject override tags."""
    return (
        text.replace("\\", "\\\\").replace("{", "(").replace("}", ")")
        .replace("\r", " ").replace("\n", "\\N").strip()
    )


_ARABIC_RE = re.compile(r"[؀-ۿݐ-ݿࢠ-ࣿ]")


def _karaoke_text(phrase: Dict, animate: bool) -> str:
    """Build the ASS Text for one phrase. With per-word timings it emits a `\\kf`
    karaoke sweep so each word lights up (SecondaryColour -> PrimaryColour) exactly
    as it's spoken; otherwise plain text. A short pop-in scale sells the 'edited by a
    human' feel."""
    words = phrase.get("words") or []
    intro = r"{\fad(90,60)\t(0,140,\fscx108\fscy108)\t(140,240,\fscx100\fscy100)}" if animate else ""
    full = _clean_text(str(phrase.get("text", "")))
    # Arabic is a connected RTL script: splitting it with per-word \kf tags breaks
    # letter-joining AND bidi word order (renders reversed/garbled). So for Arabic we
    # keep the text as one run (correct shaping) with only the whole-line pop-in.
    if _ARABIC_RE.search(full):
        return intro + full
    if not words:
        return intro + full

    p_start = float(phrase.get("start", words[0]["start"]))
    p_end = float(phrase.get("end", words[-1]["end"]))
    parts = []
    for i, w in enumerate(words):
        nxt = float(words[i + 1]["start"]) if i + 1 < len(words) else p_end
        cs = max(1, int(round((nxt - float(w["start"])) * 100)))  # sweep duration
        tok = _clean_text(str(w.get("word", "")))
        if tok:
            parts.append(fr"{{\kf{cs}}}{tok}")
    # Lead-in gap before the first word (if the line shows slightly early).
    lead = max(0, int(round((float(words[0]["start"]) - p_start) * 100)))
    prefix = fr"{{\kf{lead}}}" if lead else ""
    return intro + prefix + " ".join(parts)


def build_ass(
    phrases: List[Dict], width: int, height: int, style: str = "modern_dark",
    font: str = "Arial", animate: bool = True,
) -> str:
    """Render caption phrases into a complete ASS document sized to width x height.

    animate=True adds karaoke word-highlighting + a pop-in — the difference between
    'AI subtitles' and a professionally edited reel. Set CAPTION_ANIM=0 upstream to
    disable."""
    fill, border, text_color = _STYLES.get(style, _STYLES["modern_dark"])
    highlight = _HIGHLIGHT.get(style, _HIGHLIGHT["modern_dark"])

    base = min(width, height)
    font_size = max(18, round(base * 0.066))       # punchy, readable on a phone
    box_pad = max(2, round(font_size * 0.30))       # opaque-box padding around text
    margin_v = max(20, round(height * 0.10))         # lift off the very bottom edge
    margin_h = max(20, round(width * 0.06))

    # PrimaryColour = the spoken/active word (highlight); SecondaryColour = the
    # not-yet-spoken word (base). \kf sweeps Secondary -> Primary per word.
    primary = _ass_color(highlight) if animate else _ass_color(text_color)
    secondary = _ass_color(text_color)

    header = "\n".join([
        "[Script Info]",
        "ScriptType: v4.00+",
        f"PlayResX: {width}",
        f"PlayResY: {height}",
        "WrapStyle: 0",
        "ScaledBorderAndShadow: yes",
        "",
        "[V4+ Styles]",
        ("Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, "
         "OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, "
         "ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, "
         "MarginL, MarginR, MarginV, Encoding"),
        # BorderStyle=3 => opaque box. libass fills the box with OutlineColour, so the
        # card colour goes there; BackColour is the (offset) shadow behind the box.
        (f"Style: Default,{font},{font_size},{primary},{secondary},"
         f"{_ass_color(fill)},{_ass_color(border)},1,0,0,0,100,100,0,0,3,"
         f"{box_pad},3,2,{margin_h},{margin_h},{margin_v},1"),
        "",
        "[Events]",
        ("Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, "
         "Effect, Text"),
    ])

    lines = []
    for p in phrases:
        body = _karaoke_text(p, animate)
        if not body:
            continue
        start = _ass_time(float(p.get("start", 0.0)))
        end = _ass_time(float(p.get("end", 0.0)))
        lines.append(f"Dialogue: 0,{start},{end},Default,,0,0,0,,{body}")

    return header + "\n" + "\n".join(lines) + "\n"
