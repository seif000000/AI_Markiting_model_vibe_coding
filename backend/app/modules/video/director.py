"""AI Director — the LLM edit-planner.

Reads the video's transcript (caption lines + timings) and *auto-plans* the edit:
which stickers/emoji to drop where, and whether to punch-zoom on emphasis. It emits
the SAME overlay-cue shape the manual editor uses, so its output lands straight onto
the timeline layers for the user to tweak before re-rendering. Human-in-the-loop by
design — the Director proposes, the user disposes.

Uses the existing LLM gateway (free Gemini now, any provider later). Best-effort:
if the LLM is unavailable or returns junk, we return an empty plan and the UI just
shows "no suggestions" rather than failing.
"""
from __future__ import annotations

import asyncio
from typing import Dict, List, Optional

from app.core.json_utils import extract_json
from app.core.logging import get_logger
from app.modules.video import overlays as ov_lib
from app.providers.llm.gateway import get_llm_gateway

logger = get_logger(__name__)

# ── LLM refinement of the deterministic content profile ─────────────────────
# The free analyzer (analysis.py) always produces a profile; when an LLM key IS
# configured, this lets the model confirm/correct it and nudge a few knobs to match
# the content's real intent — richer than keyword matching alone. Best-effort with a
# short timeout, so a dead/absent key just leaves the free profile untouched.
_REFINE_SYSTEM = (
    "You are a professional short-form (Reels/TikTok) video editor. You are given the "
    "Arabic transcript of a clip and a DETECTED edit profile. Confirm it or correct it, "
    "and optionally fine-tune a couple of knobs to fit the content's real intent.\n"
    "Allowed profile: educational | promo | hype | talk\n"
    "Allowed music_mood: calm | neutral | upbeat\n"
    "Allowed caption_style: bold_yellow | modern_dark | clean_white\n"
    "Return ONLY JSON, omitting any field you don't want to change, no prose:\n"
    '{"profile":"...","music_mood":"...","caption_style":"...","cta_stickers":true}'
)


async def refine_params(
    words: List[Dict], profile: str, params: Dict, *, timeout: float = 15.0
) -> Optional[Dict]:
    """Ask the LLM to review the detected profile and return param OVERRIDES (or None).

    Never raises and never blocks long: on no key / dead key / junk it returns None and
    the caller keeps the deterministic profile. When the model corrects the profile we
    adopt that profile's full recipe, then apply any specific knob it set.
    """
    text = " ".join(str(w.get("word", "")) for w in (words or [])).strip()[:1200]
    if not text:
        return None
    user = f"DETECTED PROFILE: {profile}\n\nTRANSCRIPT:\n{text}"
    try:
        res = await asyncio.wait_for(
            get_llm_gateway().prompt(user, system=_REFINE_SYSTEM, temperature=0.2),
            timeout=timeout,
        )
    except Exception as exc:  # noqa: BLE001 — no key / timeout / provider error
        logger.info("refine_params skipped (%s)", exc)
        return None
    data = extract_json(getattr(res, "text", ""), default={}) or {}
    if not isinstance(data, dict):
        return None

    from app.modules.video.analysis import PROFILES
    out: Dict = {}
    new_profile = str(data.get("profile", "")).strip().lower()
    if new_profile in PROFILES and new_profile != profile:
        out.update(PROFILES[new_profile])            # adopt the corrected recipe
    mood = str(data.get("music_mood", "")).strip().lower()
    if mood in ("calm", "neutral", "upbeat"):
        out["music_mood"] = mood
    style = str(data.get("caption_style", "")).strip().lower()
    if style in ("bold_yellow", "modern_dark", "clean_white"):
        out["caption_style"] = style
    if isinstance(data.get("cta_stickers"), bool):
        out["cta_stickers"] = data["cta_stickers"]
    if out:
        logger.info("LLM refined montage profile '%s' → %s", profile, {k: out[k] for k in out if k in
                    ("music_mood", "caption_style", "cta_stickers")} or "profile-swap")
    return out or None

_SYSTEM = (
    "You are a professional short-form (Reels/TikTok) video editor. You are given the "
    "Arabic transcript of a talking-head clip as timed lines, and a CATALOG of sticker "
    "images (each with an id + what it means). Plan an engaging edit by placing 3-8 "
    "stickers at the RIGHT moments:\n"
    "- Put like/share/subscribe/follow stickers near calls-to-action (when the speaker "
    "asks to like, follow, subscribe, or at the very end).\n"
    "- Put fire/100/star/party/clap/wow stickers on emphatic, exciting or punchy lines.\n"
    "- Put check on confirmations/results; point to draw attention.\n"
    "Rules: each sticker's start/end must be within the video; keep them SHORT (1-2.5s); "
    "position them in the upper third (y~0.18) or lower third (y~0.82) and off-centre "
    "horizontally (x~0.25/0.5/0.75) so they never cover the speaker's face. Pick an "
    "animation from: pop, fade, slide-up, slide-down, slide-left, slide-right, bounce, "
    "shake. Also decide smart_zoom (true if the clip has clear emphasis beats worth "
    "punching in on).\n"
    "Return ONLY JSON, no prose:\n"
    '{"overlays":[{"file":"<catalog id>","start":<s>,"end":<s>,"x":<0..1>,"y":<0..1>,'
    '"anim":"<preset>","reason":"<short>"}],"smart_zoom":<bool>}'
)

_ANIMS = {"pop", "fade", "slide-up", "slide-down", "slide-left", "slide-right", "bounce", "shake", "none"}


def _library() -> List[dict]:
    """Full builtin sticker items (id, name, url) the Director may choose from."""
    return [it for it in ov_lib.list_overlays() if it.get("builtin")]


def _transcript_text(captions: List[dict], limit: int = 60) -> str:
    lines = []
    for c in captions[:limit]:
        txt = str(c.get("text", "")).strip()
        if txt:
            lines.append(f"[{float(c.get('start', 0.0)):.1f}-{float(c.get('end', 0.0)):.1f}] {txt}")
    return "\n".join(lines)


async def autodirect(captions: List[dict], duration: float) -> dict:
    """Return {overlays: [OverlayCue...], effects: ["smart"?]} suggested by the LLM.
    Never raises — returns an empty plan on any failure."""
    library = _library()
    by_id = {it["id"]: it for it in library}
    valid_ids = set(by_id)
    if not captions or not library:
        return {"overlays": [], "effects": []}

    catalog_txt = "\n".join(f'- {it["id"]}: {it["name"]}' for it in library)
    user = (
        f"VIDEO LENGTH: {duration:.1f} seconds\n\n"
        f"STICKER CATALOG:\n{catalog_txt}\n\n"
        f"TRANSCRIPT:\n{_transcript_text(captions)}"
    )
    try:
        res = await get_llm_gateway().prompt(user, system=_SYSTEM, temperature=0.5)
        plan = extract_json(res.text, default={}) or {}
    except Exception as exc:  # noqa: BLE001
        logger.warning("autodirect LLM call failed: %s", exc)
        return {"overlays": [], "effects": []}

    raw = plan.get("overlays") if isinstance(plan, dict) else None
    overlays: List[dict] = []
    for o in (raw or [])[:8]:
        try:
            fid = str(o.get("file", "")).strip()
            if fid not in valid_ids:
                continue
            start = max(0.0, min(float(duration), float(o.get("start", 0.0))))
            end = max(start + 0.4, min(float(duration), float(o.get("end", start + 2.0))))
            anim = str(o.get("anim", "pop")).lower()
            overlays.append({
                "file": fid,
                "name": by_id[fid]["name"],
                "url": by_id[fid]["url"],
                "start": round(start, 2),
                "end": round(end, 2),
                "x": min(1.0, max(0.0, float(o.get("x", 0.5)))),
                "y": min(1.0, max(0.0, float(o.get("y", 0.2)))),
                "width": 0.28,
                "scale": 1.0,
                "anim": anim if anim in _ANIMS else "pop",
                "opacity": 1.0,
                "rotate": 0.0,
                "reason": str(o.get("reason", ""))[:120],
            })
        except (TypeError, ValueError):
            continue

    effects: List[str] = []
    if isinstance(plan, dict) and bool(plan.get("smart_zoom")):
        effects.append("smart")
    logger.info("autodirect: %d overlay suggestion(s), smart_zoom=%s", len(overlays), "smart" in effects)
    return {"overlays": overlays, "effects": effects}
