"""Motion-graphics generators (PIL) — the CapCut/Premiere-style GFX a pro editor adds.

Each function renders a tightly-cropped transparent PNG that the EXISTING animated
overlay pass (`providers/video/overlays.py`) then pops / slides / bounces onto the
video. So the whole GFX toolkit reuses the renderer we already have — we only supply
the artwork:

  • lower_third(name, subtitle)  – the name/title bar that slides in bottom-left
  • callout(text)               – a rounded label box with a pointer tail (annotation)
  • arrow(direction)            – a thick accent arrow to point at something
  • circle_highlight()          – a bold ring to circle a face/object
  • progress_dot() / chapter    – small chips

Pure PIL + arabic_reshaper/bidi (already required). Cached by a hash of their inputs so
a job never repaints the same graphic twice. No MoviePy, no network — cheap + portable.
"""
from __future__ import annotations

import hashlib
import os
import re
from typing import Optional, Tuple

from app.core.logging import get_logger
from app.modules.video.textcards import _bold_font, _shape

logger = get_logger(__name__)

_ARABIC_RE = re.compile(r"[؀-ۿݐ-ݿࢠ-ࣿ]")

# Brand-ish accents shared across the montage (mirror the bold_yellow caption system).
_ACCENT = {
    "yellow": (250, 204, 21),
    "white": (245, 245, 245),
    "red": (239, 68, 68),
    "green": (16, 185, 129),
    "blue": (56, 132, 255),
    "cyan": (34, 211, 238),
}
_DARK = (15, 17, 20)


def _key(*parts) -> str:
    raw = "|".join(str(p) for p in parts).encode("utf-8")
    return hashlib.sha1(raw).hexdigest()[:16]


def _draw():
    from PIL import Image, ImageDraw
    return Image, ImageDraw


# ---------------------------------------------------------------------------
# Lower third — name + role bar (slides in on the free side, bottom of frame)
# ---------------------------------------------------------------------------
def lower_third(
    name: str, out_dir: str, *, subtitle: str = "",
    accent: str = "yellow", width_px: int = 900,
) -> Optional[str]:
    """A broadcast-style lower-third: a dark rounded bar with a bright accent stripe,
    a bold NAME and a lighter subtitle under it. Returned PNG is sized so the overlay
    pass can place it at ~0.6 frame-width. None if PIL is missing / name is empty."""
    name = (name or "").strip()
    if not name:
        return None
    try:
        Image, ImageDraw = _draw()
    except Exception as exc:  # noqa: BLE001
        logger.warning("motion.lower_third: Pillow missing (%s)", exc)
        return None
    os.makedirs(out_dir, exist_ok=True)
    dst = os.path.join(out_dir, f"lt_{_key(name, subtitle, accent, width_px)}.png")
    if os.path.exists(dst):
        return dst

    acc = _ACCENT.get(accent, _ACCENT["yellow"])
    name_px = max(30, int(width_px * 0.075))
    sub_px = max(20, int(width_px * 0.045))
    name_font = _bold_font(name_px)
    sub_font = _bold_font(sub_px)
    pad = int(width_px * 0.05)
    stripe_w = max(8, int(width_px * 0.018))

    n_shaped = _shape(name)
    s_shaped = _shape(subtitle) if subtitle else ""

    probe = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
    n_l, n_t, n_r, n_b = probe.textbbox((0, 0), n_shaped, font=name_font)
    nh = n_b - n_t
    sh = 0
    if s_shaped:
        s_l, s_t, s_r, s_b = probe.textbbox((0, 0), s_shaped, font=sub_font)
        sh = s_b - s_t
    gap = int(name_px * 0.25) if s_shaped else 0
    bar_h = pad * 2 + nh + gap + sh
    W, H = width_px, bar_h + 16  # +16 for the soft shadow

    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    # soft shadow behind the bar
    d.rounded_rectangle([6, 10, W - 2, H - 2], radius=int(H * 0.18), fill=(0, 0, 0, 90))
    # the dark bar
    d.rounded_rectangle([0, 4, W - 8, H - 8], radius=int(H * 0.18), fill=(*_DARK, 232))
    # bright accent stripe on the leading edge
    d.rounded_rectangle([pad - stripe_w - 6, pad, pad - 6, H - pad - 4],
                        radius=stripe_w // 2, fill=(*acc, 255))
    tx = pad + 6
    # name (accent) + subtitle (soft white)
    d.text((tx, pad - n_t), n_shaped, font=name_font, fill=(*acc, 255))
    if s_shaped:
        d.text((tx, pad + nh + gap - s_t), s_shaped, font=sub_font, fill=(225, 228, 232, 255))
    img.save(dst)
    return dst


# ---------------------------------------------------------------------------
# Callout — a rounded label box with a small pointer tail (annotate a thing)
# ---------------------------------------------------------------------------
def callout(
    text: str, out_dir: str, *, accent: str = "yellow",
    tail: str = "down", font_px: int = 68,
) -> Optional[str]:
    """A rounded, filled label box with a triangular pointer tail — points AT something
    on screen ("هنا!", a price, a feature). `tail` ∈ {down,up,left,right,none}."""
    text = (text or "").strip()
    if not text:
        return None
    try:
        Image, ImageDraw = _draw()
    except Exception:  # noqa: BLE001
        return None
    os.makedirs(out_dir, exist_ok=True)
    dst = os.path.join(out_dir, f"co_{_key(text, accent, tail, font_px)}.png")
    if os.path.exists(dst):
        return dst

    acc = _ACCENT.get(accent, _ACCENT["yellow"])
    font = _bold_font(font_px)
    shaped = _shape(text)
    padx, pady = int(font_px * 0.5), int(font_px * 0.34)
    tail_len = int(font_px * 0.5)

    probe = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
    l, t, r, b = probe.textbbox((0, 0), shaped, font=font)
    tw, th = r - l, b - t
    box_w, box_h = tw + padx * 2, th + pady * 2
    extra_x = tail_len if tail in ("left", "right") else 0
    extra_y = tail_len if tail in ("up", "down") else 0
    W, H = box_w + extra_x + 12, box_h + extra_y + 12

    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    bx0 = tail_len if tail == "left" else 6
    by0 = tail_len if tail == "up" else 6
    bx1, by1 = bx0 + box_w, by0 + box_h
    # shadow + filled box
    d.rounded_rectangle([bx0 + 4, by0 + 6, bx1 + 4, by1 + 6], radius=int(box_h * 0.28), fill=(0, 0, 0, 80))
    d.rounded_rectangle([bx0, by0, bx1, by1], radius=int(box_h * 0.28), fill=(*acc, 255))
    # pointer tail
    cx, cy = (bx0 + bx1) // 2, (by0 + by1) // 2
    if tail == "down":
        d.polygon([(cx - tail_len // 2, by1 - 2), (cx + tail_len // 2, by1 - 2), (cx, by1 + tail_len)], fill=(*acc, 255))
    elif tail == "up":
        d.polygon([(cx - tail_len // 2, by0 + 2), (cx + tail_len // 2, by0 + 2), (cx, by0 - tail_len)], fill=(*acc, 255))
    elif tail == "left":
        d.polygon([(bx0 + 2, cy - tail_len // 2), (bx0 + 2, cy + tail_len // 2), (bx0 - tail_len, cy)], fill=(*acc, 255))
    elif tail == "right":
        d.polygon([(bx1 - 2, cy - tail_len // 2), (bx1 - 2, cy + tail_len // 2), (bx1 + tail_len, cy)], fill=(*acc, 255))
    # dark, legible text on the bright box
    d.text((bx0 + padx - l, by0 + pady - t), shaped, font=font, fill=_DARK)
    img.save(dst)
    return dst


# ---------------------------------------------------------------------------
# Arrow — a thick accent arrow (point at a subject)
# ---------------------------------------------------------------------------
def arrow(
    out_dir: str, *, direction: str = "right", accent: str = "yellow", size_px: int = 260,
) -> Optional[str]:
    """A bold arrow with a dark outline, pointing `direction` ∈ {right,left,up,down}."""
    try:
        Image, ImageDraw = _draw()
    except Exception:  # noqa: BLE001
        return None
    os.makedirs(out_dir, exist_ok=True)
    dst = os.path.join(out_dir, f"ar_{_key(direction, accent, size_px)}.png")
    if os.path.exists(dst):
        return dst
    acc = _ACCENT.get(accent, _ACCENT["yellow"])
    S = size_px
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    # arrow pointing RIGHT in a unit box, then rotate for other directions
    m = S * 0.16                      # margin
    shaft_top, shaft_bot = S * 0.38, S * 0.62
    head_x = S * 0.60
    pts = [
        (m, shaft_top), (head_x, shaft_top), (head_x, S * 0.24),
        (S - m, S * 0.5), (head_x, S * 0.76), (head_x, shaft_bot), (m, shaft_bot),
    ]
    # dark outline (draw slightly larger) then accent fill
    d.polygon(pts, fill=(*_DARK, 235))
    inset = S * 0.03
    pts_in = [(x + (inset if x < S * 0.5 else -inset), y) for (x, y) in pts]
    d.polygon(pts_in, fill=(*acc, 255))
    rot = {"right": 0, "up": 90, "left": 180, "down": 270}.get(direction, 0)
    if rot:
        img = img.rotate(rot, expand=True)
    img.save(dst)
    return dst


# ---------------------------------------------------------------------------
# Circle highlight — a bold ring to circle a face/object (hand-drawn feel)
# ---------------------------------------------------------------------------
def circle_highlight(
    out_dir: str, *, accent: str = "red", size_px: int = 420, aspect: float = 1.0,
) -> Optional[str]:
    """A thick ring with a transparent centre — 'circle this' annotation. `aspect`>1
    makes a wider ellipse (good for circling a face). Two slightly-offset strokes give
    it a lively marker-pen look rather than a sterile perfect circle."""
    try:
        Image, ImageDraw = _draw()
    except Exception:  # noqa: BLE001
        return None
    os.makedirs(out_dir, exist_ok=True)
    dst = os.path.join(out_dir, f"ci_{_key(accent, size_px, round(aspect, 2))}.png")
    if os.path.exists(dst):
        return dst
    acc = _ACCENT.get(accent, _ACCENT["red"])
    W = size_px
    H = int(size_px / max(0.4, aspect))
    img = Image.new("RGBA", (W + 20, H + 20), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    sw = max(6, int(size_px * 0.035))
    d.ellipse([10, 10, W + 8, H + 8], outline=(*acc, 255), width=sw)
    # second, slightly rotated/offset pass for the sketched marker feel
    d.ellipse([16, 6, W + 4, H + 12], outline=(*acc, 190), width=max(3, sw // 2))
    img.save(dst)
    return dst


# ---------------------------------------------------------------------------
# Progress dot / chapter chip — tiny label (e.g. "1/3", section title)
# ---------------------------------------------------------------------------
def chip(
    text: str, out_dir: str, *, accent: str = "yellow", font_px: int = 46,
) -> Optional[str]:
    """A small pill chip — step counters ("١/٣"), section tags. Accent fill, dark text."""
    text = (text or "").strip()
    if not text:
        return None
    try:
        Image, ImageDraw = _draw()
    except Exception:  # noqa: BLE001
        return None
    os.makedirs(out_dir, exist_ok=True)
    dst = os.path.join(out_dir, f"ch_{_key(text, accent, font_px)}.png")
    if os.path.exists(dst):
        return dst
    acc = _ACCENT.get(accent, _ACCENT["yellow"])
    font = _bold_font(font_px)
    shaped = _shape(text)
    px, py = int(font_px * 0.55), int(font_px * 0.28)
    probe = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
    l, t, r, b = probe.textbbox((0, 0), shaped, font=font)
    tw, th = r - l, b - t
    W, H = tw + px * 2 + 8, th + py * 2 + 8
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([4, 4, W - 4, H - 4], radius=H // 2, fill=(*acc, 255))
    d.text((px + 4 - l, py + 4 - t), shaped, font=font, fill=_DARK)
    img.save(dst)
    return dst


def measure(png_path: str) -> Tuple[int, int]:
    """(w, h) of a rendered graphic — lets callers pick a display width fraction."""
    from PIL import Image
    with Image.open(png_path) as im:
        return im.size
