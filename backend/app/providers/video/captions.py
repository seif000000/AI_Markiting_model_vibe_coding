"""Caption frame rendering with PIL.

Produces a transparent RGBA frame with a glassmorphic caption card — migrated and
generalized from the prototype so it adapts to any output size. Returns a numpy
array the MoviePy composer overlays. Depends only on PIL + numpy (no MoviePy),
so it is unit-testable on its own.
"""
from __future__ import annotations

import re
from typing import Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageFont

_ARABIC_RE = re.compile(r"[؀-ۿݐ-ݿࢠ-ࣿ]")


def _shape_rtl(text: str) -> str:
    """PIL can't join Arabic letters or lay them out right-to-left. Reshape the
    glyphs into their connected forms and apply the bidi algorithm so the text
    renders correctly. Latin text is returned unchanged."""
    if not _ARABIC_RE.search(text):
        return text
    try:
        import arabic_reshaper
        from bidi.algorithm import get_display

        return get_display(arabic_reshaper.reshape(text))
    except Exception:  # noqa: BLE001 — never let caption shaping break a render
        return text


# style presets: (card_fill_rgba, border_rgba, text_rgba)
STYLES = {
    "modern_dark": ((30, 41, 59, 220), (99, 102, 241, 255), (255, 255, 255, 255)),
    "bold_yellow": ((15, 15, 15, 230), (250, 204, 21, 255), (250, 204, 21, 255)),
    "clean_white": ((255, 255, 255, 235), (226, 232, 240, 255), (15, 23, 42, 255)),
}


def _font(size: int):
    for name in ("arial.ttf", "DejaVuSans.ttf", "segoeui.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


def render_caption(text: str, width: int, height: int, style: str = "modern_dark") -> np.ndarray:
    text = _shape_rtl(text)
    fill, border, text_color = STYLES.get(style, STYLES["modern_dark"])
    img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    font_size = max(20, int(width * 0.06))
    font = _font(font_size)

    card_w = int(width * 0.86)
    card_h = int(height * 0.13)
    card_x = (width - card_w) // 2
    card_y = int(height * 0.72)  # lower third

    draw.rounded_rectangle(
        [card_x, card_y, card_x + card_w, card_y + card_h],
        radius=int(card_h * 0.18), fill=fill, outline=border, width=2,
    )

    bbox = draw.textbbox((0, 0), text, font=font)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    tx = (width - tw) // 2
    ty = card_y + (card_h - th) // 2 - bbox[1]

    draw.text((tx + 2, ty + 2), text, font=font, fill=(0, 0, 0, 120))  # shadow
    draw.text((tx, ty), text, font=font, fill=text_color)
    return np.array(img)


def caption_dimensions(size: Tuple[int, int]) -> dict:
    """Small helper exposed for tests / previews."""
    w, h = size
    return {"width": w, "height": h, "font_px": max(20, int(w * 0.06))}
