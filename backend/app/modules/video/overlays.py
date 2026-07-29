"""Image/sticker overlay library for the Video Studio timeline.

Mirrors the SFX library: a **starter pack** of transparent PNG stickers ships in the
repo (`backend/assets/overlays/`) and is copied into the served storage folder on
first use; the user can **upload their own** images (logos, custom stickers) on top.
Both live under `storage/overlays/` and are served via `/media/`.

The starter pack is generated with Pillow (emoji glyphs via the OS colour-emoji font
+ text badges) — 100% free, no licensing. Generation is best-effort and only runs
once; whatever PNGs exist are what the library serves, so a fresh clone that already
has the committed pack needs no font at all.
"""
from __future__ import annotations

import os
import shutil
from typing import List, Optional

from app.core.config import settings
from app.core.errors import BadRequestError
from app.core.logging import get_logger

logger = get_logger(__name__)

_ALLOWED = (".png", ".webp", ".jpg", ".jpeg", ".gif")

# Friendly Arabic labels for the bundled starter pack (filename stem -> label).
_STARTER_LABELS = {
    "like": "لايك 👍", "love": "قلب ❤️", "fire": "نار 🔥", "bell": "جرس 🔔",
    "hundred": "مية مية 💯", "wow": "واو 😮", "party": "احتفال 🎉", "star": "نجمة ⭐",
    "check": "صح ✅", "point": "إشارة 👉", "clap": "تصفيق 👏", "rocket": "صاروخ 🚀",
    # editor-vocabulary emojis (used by the semantic auto-montage layer)
    "money": "فلوس 💰", "eyes": "بص 👀", "mindblown": "صدمة 🤯", "warning": "تحذير ⚠️",
    "idea": "فكرة 💡", "muscle": "قوة 💪", "target": "هدف 🎯", "gift": "هدية 🎁",
    "laugh": "ضحك 😂", "think": "تفكير 🤔", "ok": "تمام 👌", "clock": "وقت ⏰",
    "heart_eyes": "إعجاب 😍", "cry": "عياط 😭", "pray": "شكراً 🙏", "sad":"زعل 😞",
    "badge_like": "زر لايك", "badge_share": "زر شير", "badge_follow": "زر متابعة",
    "badge_subscribe": "زر اشتراك", "ar_like": "اعمل لايك", "ar_subscribe": "اشترك",
    "ar_follow": "تابعنا",
}

# The starter pack definition: emoji stickers + text badges.
_EMOJI = {
    "like": "👍", "love": "❤️", "fire": "🔥", "bell": "🔔", "hundred": "💯",
    "wow": "😮", "party": "🎉", "star": "⭐", "check": "✅", "point": "👉",
    "clap": "👏", "rocket": "🚀",
    # richer vocabulary so the semantic montage can match meaning → the right emoji
    "money": "💰", "eyes": "👀", "mindblown": "🤯", "warning": "⚠️", "idea": "💡",
    "muscle": "💪", "target": "🎯", "gift": "🎁", "laugh": "😂", "think": "🤔",
    "ok": "👌", "clock": "⏰", "heart_eyes": "😍", "cry": "😭", "pray": "🙏", "sad": "😞",
}
_BADGES_EN = {
    "badge_like": ("LIKE", (239, 68, 68)),
    "badge_share": ("SHARE", (99, 102, 241)),
    "badge_follow": ("FOLLOW", (16, 185, 129)),
    "badge_subscribe": ("SUBSCRIBE", (244, 63, 94)),
}
_BADGES_AR = {
    "ar_like": ("اعمل لايك", (99, 102, 241)),
    "ar_subscribe": ("اشترك دلوقتي", (239, 68, 68)),
    "ar_follow": ("تابعنا", (16, 185, 129)),
}


def _starter_dir() -> str:
    here = os.path.dirname(os.path.abspath(__file__))
    root = os.path.abspath(os.path.join(here, "..", "..", ".."))  # backend/
    return os.path.join(root, "assets", "overlays")


def library_dir() -> str:
    return os.path.join(settings.storage_dir, "overlays")


# ---------- starter-pack generation (Pillow) ----------
def _emoji_font(size: int):
    from PIL import ImageFont
    for path in (
        os.getenv("EMOJI_FONT_FILE", ""),
        os.path.join(os.getenv("WINDIR", r"C:\Windows"), "Fonts", "seguiemj.ttf"),
        "/System/Library/Fonts/Apple Color Emoji.ttc",
        "/usr/share/fonts/truetype/noto/NotoColorEmoji.ttf",
    ):
        if path and os.path.exists(path):
            try:
                return ImageFont.truetype(path, size)
            except Exception:  # noqa: BLE001
                continue
    return None


def _bold_font(size: int):
    from PIL import ImageFont
    win = os.path.join(os.getenv("WINDIR", r"C:\Windows"), "Fonts")
    for path in (os.path.join(win, "segoeuib.ttf"), os.path.join(win, "arialbd.ttf"),
                 os.path.join(win, "tahomabd.ttf")):
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, size)
            except Exception:  # noqa: BLE001
                continue
    return ImageFont.load_default()


def _shape_ar(text: str) -> str:
    try:
        import arabic_reshaper
        from bidi.algorithm import get_display
        return get_display(arabic_reshaper.reshape(text))
    except Exception:  # noqa: BLE001
        return text


def _render_emoji_png(glyph: str, dst: str) -> bool:
    from PIL import Image, ImageDraw
    font = _emoji_font(160)
    if font is None:
        return False
    img = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    try:
        # Colour glyph, centred. embedded_color renders the COLR/CBDT emoji bitmap.
        d.text((128, 128), glyph, font=font, anchor="mm", embedded_color=True)
    except Exception:  # noqa: BLE001
        return False
    img.save(dst)
    return True


def _render_badge_png(text: str, bg, dst: str, rtl: bool = False) -> bool:
    from PIL import Image, ImageDraw
    label = _shape_ar(text) if rtl else text
    font = _bold_font(64)
    pad_x, pad_y = 48, 28
    tmp = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
    l, t, r, b = tmp.textbbox((0, 0), label, font=font)
    tw, th = r - l, b - t
    W, H = tw + pad_x * 2, th + pad_y * 2
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    radius = H // 2
    d.rounded_rectangle([0, 0, W - 1, H - 1], radius=radius, fill=(*bg, 235))
    d.text((W / 2, H / 2), label, font=font, anchor="mm", fill=(255, 255, 255, 255))
    img.save(dst)
    return True


def _generate_starter(dst: str) -> None:
    """Create the starter PNGs into `dst` (idempotent — skips ones that exist)."""
    os.makedirs(dst, exist_ok=True)
    try:
        from PIL import Image  # noqa: F401
    except Exception as exc:  # noqa: BLE001
        logger.warning("Pillow missing; cannot generate overlay starter pack: %s", exc)
        return
    for stem, glyph in _EMOJI.items():
        out = os.path.join(dst, f"{stem}.png")
        if not os.path.exists(out):
            try:
                _render_emoji_png(glyph, out)
            except Exception as exc:  # noqa: BLE001
                logger.warning("emoji sticker '%s' failed: %s", stem, exc)
    for stem, (text, bg) in _BADGES_EN.items():
        out = os.path.join(dst, f"{stem}.png")
        if not os.path.exists(out):
            try:
                _render_badge_png(text, bg, out, rtl=False)
            except Exception as exc:  # noqa: BLE001
                logger.warning("badge '%s' failed: %s", stem, exc)
    for stem, (text, bg) in _BADGES_AR.items():
        out = os.path.join(dst, f"{stem}.png")
        if not os.path.exists(out):
            try:
                _render_badge_png(text, bg, out, rtl=True)
            except Exception as exc:  # noqa: BLE001
                logger.warning("badge '%s' failed: %s", stem, exc)


def ensure_library() -> str:
    """Make sure storage/overlays exists and holds the starter pack, then return it."""
    dst = library_dir()
    os.makedirs(dst, exist_ok=True)
    src = _starter_dir()
    # Populate the committed starter dir on first ever run (dev machine), so it can be
    # committed for portability; on a fresh clone the PNGs already exist here.
    if not (os.path.isdir(src) and any(n.lower().endswith(".png") for n in os.listdir(src))):
        _generate_starter(src)
    if os.path.isdir(src):
        for name in os.listdir(src):
            if name.lower().endswith(_ALLOWED) and not os.path.exists(os.path.join(dst, name)):
                try:
                    shutil.copyfile(os.path.join(src, name), os.path.join(dst, name))
                except OSError as exc:
                    logger.warning("overlay starter copy failed (%s): %s", name, exc)
    return dst


def _label(stem: str, builtin: bool) -> str:
    if builtin and stem.lower() in _STARTER_LABELS:
        return _STARTER_LABELS[stem.lower()]
    return stem.replace("_", " ").replace("-", " ").strip().title()


def list_overlays() -> List[dict]:
    """All library images, starter pack first, each ready for the overlay editor."""
    d = ensure_library()
    starter = set(os.listdir(_starter_dir())) if os.path.isdir(_starter_dir()) else set()
    items: List[dict] = []
    for name in sorted(os.listdir(d)):
        if not name.lower().endswith(_ALLOWED):
            continue
        stem = os.path.splitext(name)[0]
        builtin = name in starter
        items.append({
            "id": name,
            "name": _label(stem, builtin),
            "url": f"/media/overlays/{name}",
            "builtin": builtin,
        })
    items.sort(key=lambda x: (not x["builtin"], x["name"]))
    return items


def save_upload(filename: str, data: bytes) -> dict:
    """Persist an uploaded image into the overlay library and return its item."""
    ext = os.path.splitext(filename or "")[1].lower()
    if ext not in _ALLOWED:
        raise BadRequestError("Unsupported image format. Use png, webp, jpg or gif.")
    if not data:
        raise BadRequestError("The uploaded image is empty.")
    import uuid
    stem = os.path.splitext(os.path.basename(filename))[0][:40] or "image"
    safe = "".join(c for c in stem if c.isalnum() or c in " _-").strip() or "image"
    dst_name = f"{safe}_{uuid.uuid4().hex[:6]}{ext}"
    d = ensure_library()
    with open(os.path.join(d, dst_name), "wb") as fh:
        fh.write(data)
    return {
        "id": dst_name,
        "name": _label(safe, False),
        "url": f"/media/overlays/{dst_name}",
        "builtin": False,
    }


def resolve(file_id: str) -> Optional[str]:
    """Map a cue's `file` id to an on-disk path, guarding against path traversal.

    Accepts a full filename ('fire.png') OR a bare id ('fire') — the auto-montage's
    semantic/emotion cues and the timeline editor use bare ids, while the library list
    exposes '.png' filenames, so we try both."""
    if not file_id:
        return None
    name = os.path.basename(file_id)
    ld = library_dir()
    candidates = [name] if "." in name else [name, f"{name}.png"]
    for cand in candidates:
        path = os.path.join(ld, cand)
        if os.path.exists(path):
            return path
    return None
