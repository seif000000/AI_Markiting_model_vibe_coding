"""Generated text cards (PIL) for the auto-montage — the punchy on-screen words.

The reference reels put the emphatic word ("سهلة", "بالتفصيل") on screen as a BIG
bold yellow word with a thick dark outline that pops in. We render exactly that as a
tightly-cropped transparent PNG, then feed it to the existing animated-overlay pass
(`providers/video/overlays.py`) with a `pop`/`bounce` animation — so the whole
CapCut-style keyword effect reuses the renderer we already have.

Pure PIL + arabic_reshaper/bidi (already required for captions). No MoviePy, no I/O
beyond writing the PNG, so it is cheap and unit-testable. Cards are cached by a hash
of their (text, style) so re-rendering a job never repaints the same word twice.
"""
from __future__ import annotations

import hashlib
import os
import re
from typing import Optional, Tuple

from app.core.logging import get_logger

logger = get_logger(__name__)

_ARABIC_RE = re.compile(r"[؀-ۿݐ-ݿࢠ-ࣿ]")

# Colour presets for a keyword pop: (text_rgb, outline_rgb). The yellow mirrors the
# `bold_yellow` caption style so a montage reads as one system.
_PALETTES = {
    "yellow": ((250, 204, 21), (20, 20, 20)),     # signature reels yellow on black
    "white": ((255, 255, 255), (17, 17, 17)),
    "red": ((239, 68, 68), (20, 20, 20)),
    "green": ((16, 185, 129), (12, 12, 12)),
}


def _shape(text: str) -> str:
    """Reshape + bidi so PIL lays Arabic out correctly (same as captions.py)."""
    if not _ARABIC_RE.search(text):
        return text
    try:
        import arabic_reshaper
        from bidi.algorithm import get_display

        return get_display(arabic_reshaper.reshape(text))
    except Exception:  # noqa: BLE001 — never let shaping break a render
        return text


def _bold_font(size: int):
    """A heavy, high-impact font that also shapes Arabic. Tahoma/Majalla Bold read
    great for punchy on-screen words; fall back through anything installed."""
    from PIL import ImageFont

    win = os.path.join(os.getenv("WINDIR", r"C:\Windows"), "Fonts")
    candidates = [
        os.getenv("KEYWORD_FONT_FILE", ""),
        os.path.join(win, "tahomabd.ttf"),      # Tahoma Bold — bold, very legible Arabic
        os.path.join(win, "majallab.ttf"),      # Sakkal Majalla Bold — elegant Arabic
        os.path.join(win, "arialbd.ttf"),
        os.path.join(win, "segoeuib.ttf"),
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ]
    for path in candidates:
        if path and os.path.exists(path):
            try:
                return ImageFont.truetype(path, size)
            except OSError:
                continue
    return ImageFont.load_default()


def cache_key(text: str, palette: str, font_px: int) -> str:
    raw = f"{text}|{palette}|{font_px}".encode("utf-8")
    return hashlib.sha1(raw).hexdigest()[:16]


def render_keyword(
    text: str,
    out_dir: str,
    *,
    palette: str = "yellow",
    font_px: int = 132,
    stroke_frac: float = 0.11,
) -> Optional[str]:
    """Render one punchy word to a tightly-cropped transparent PNG and return its path.

    The image is only as big as the word (+ its outline/shadow), so the overlay pass
    can size it by frame-width fraction and centre it wherever the planner asks.
    Returns None if PIL is unavailable (caller then simply skips the pop).
    """
    text = (text or "").strip()
    if not text:
        return None
    try:
        from PIL import Image, ImageDraw
    except Exception as exc:  # noqa: BLE001
        logger.warning("Pillow missing; cannot render keyword card: %s", exc)
        return None

    os.makedirs(out_dir, exist_ok=True)
    key = cache_key(text, palette, font_px)
    dst = os.path.join(out_dir, f"kw_{key}.png")
    if os.path.exists(dst):
        return dst

    text_rgb, outline_rgb = _PALETTES.get(palette, _PALETTES["yellow"])
    shaped = _shape(text)
    font = _bold_font(font_px)
    stroke = max(3, int(round(font_px * stroke_frac)))

    # Measure with the stroke included so nothing clips.
    probe = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
    l, t, r, b = probe.textbbox((0, 0), shaped, font=font, stroke_width=stroke)
    tw, th = r - l, b - t
    pad = stroke * 2 + int(font_px * 0.14)                 # room for the soft shadow
    W, H = tw + pad * 2, th + pad * 2

    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    ox, oy = pad - l, pad - t

    # 1) soft drop shadow (offset, semi-transparent) → lifts the word off the video.
    shadow_off = max(2, int(font_px * 0.05))
    draw.text((ox + shadow_off, oy + shadow_off), shaped, font=font,
              fill=(0, 0, 0, 150), stroke_width=stroke, stroke_fill=(0, 0, 0, 150))
    # 2) the word: coloured fill + thick dark outline (the reels signature).
    draw.text((ox, oy), shaped, font=font, fill=(*text_rgb, 255),
              stroke_width=stroke, stroke_fill=(*outline_rgb, 255))

    img.save(dst)
    return dst


def measure_frame_width(png_path: str) -> Tuple[int, int]:
    """(w, h) of a rendered card — lets callers pick a display width fraction."""
    from PIL import Image

    with Image.open(png_path) as im:
        return im.size
