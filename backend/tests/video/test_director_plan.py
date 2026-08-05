"""Tests for director.normalize_plan + plan_edit (AI Director Task 3 & 4)."""
import asyncio

import app.modules.video.director as director
from app.modules.video.director import normalize_plan

CM = {"duration": 20.0, "language": "ar", "segments": [
    {"id": 0, "start": 0.0, "end": 4.0, "text": "a", "salience": 0.2, "scene_id": 0, "emotion": "neutral", "on_beat": False},
    {"id": 1, "start": 4.0, "end": 8.0, "text": "b", "salience": 0.9, "scene_id": 0, "emotion": "happiness", "on_beat": True},
    {"id": 2, "start": 8.0, "end": 12.0, "text": "c", "salience": 0.5, "scene_id": 1, "emotion": "neutral", "on_beat": False},
]}


# ── Task 3: normalize_plan ──────────────────────────────────────────────
def test_moves_hook_first_and_drops_bad_ids():
    raw = {"hook_segment_id": 1, "keep": [{"segment_id": 0, "reason": "x"},
           {"segment_id": 9, "reason": "bad"}, {"segment_id": 2, "reason": "y"}],
           "chip_words": ["a", "b", "c", "d", "e"], "music_mood": "weird",
           "caption_style": "nope", "emphasis_words": ["k"], "broll_topics": ["t"],
           "reasoning": "because"}
    plan = normalize_plan(raw, CM, length_hint=None)
    assert [k["segment_id"] for k in plan["keep"]] == [1, 0, 2]   # hook first, bad id dropped
    assert len(plan["chip_words"]) == 4
    assert plan["music_mood"] == "neutral" and plan["caption_style"] == "modern_dark"
    assert plan["target_seconds"] == 12.0                          # 3 kept * 4s


def test_length_hint_wins():
    raw = {"hook_segment_id": 0, "keep": [{"segment_id": 0, "reason": "x"}]}
    assert normalize_plan(raw, CM, length_hint=30)["target_seconds"] == 30


def test_empty_keep_returns_none():
    assert normalize_plan({"keep": [{"segment_id": 99}]}, CM, None) is None


# ── Task 4: plan_edit (mocked gateway, no network) ──────────────────────
class _Res:
    def __init__(self, text):
        self.text = text


class _GW:
    def __init__(self, text):
        self._t = text

    async def prompt(self, user, system=None, temperature=0.3):
        return _Res(self._t)


def test_plan_edit_parses_and_normalizes(monkeypatch):
    fake = ('{"hook_segment_id":1,"keep":[{"segment_id":1,"reason":"strong"},'
            '{"segment_id":0,"reason":"setup"}],"chip_words":["نتيجة"],'
            '"music_mood":"upbeat","caption_style":"bold_yellow","emphasis_words":["a"],'
            '"broll_topics":["x"],"reasoning":"r"}')
    monkeypatch.setattr(director, "get_llm_gateway", lambda: _GW(fake))
    plan = asyncio.run(director.plan_edit(CM, "promo for teens", length_hint=30))
    assert plan["target_seconds"] == 30
    assert [k["segment_id"] for k in plan["keep"]] == [1, 0]
    assert plan["music_mood"] == "upbeat"


def test_plan_edit_llm_failure_returns_none(monkeypatch):
    class _Boom:
        async def prompt(self, *a, **k):
            raise RuntimeError("no key")
    monkeypatch.setattr(director, "get_llm_gateway", lambda: _Boom())
    assert asyncio.run(director.plan_edit(CM, "x")) is None
