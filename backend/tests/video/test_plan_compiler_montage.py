"""Reels must carry the SAME montage polish the full montage gets (SFX, stickers,
emotion emoji, motion FX, music mood) — not a bare cut + captions.

Root cause this locks down: `compile_plan` used to hardcode `sfx=[]`, so every reel
the Task-10 source pipeline produced was silent and flat while the full montage
beside it had the whole engine. See docs — systematic-debugging run 2026-08-18.
"""
import app.modules.video.plan_compiler as pc

CM = {"duration": 20.0, "language": "ar", "segments": [
    {"id": 0, "start": 0.0, "end": 4.0, "text": "مقدمة"},
    {"id": 1, "start": 4.0, "end": 8.0, "text": "نتيجة"}]}
PLAN = {"keep": [{"segment_id": 1}, {"segment_id": 0}], "hook_segment_id": 1,
        "caption_style": "modern_dark", "music_mood": "upbeat",
        "chip_words": ["نتيجة"], "emphasis_words": []}
WORDS = [{"word": "نتيجة", "start": 5.0, "end": 5.5}, {"word": "مقدمة", "start": 1.0, "end": 1.4}]

# What VideoService._plan_full_montage returns for this reel's ordered segments:
# already remapped onto the CUT (hook first: src 4-8 -> out 0-4, src 0-4 -> out 4-8).
MONTAGE = {
    "effects": ["smart_zoom"],
    "caption_style": "bold_yellow",
    "music": {"mood": "calm", "gain_db": -22.0, "enabled": True},
    "graphics": [{"gtype": "sticker", "file": "fire", "start": 0.5, "end": 1.9,
                  "x": 0.8, "y": 0.22, "width": 0.15, "scale": 1.0, "anim": "pop"}],
    "sfx": [{"file": "pop.wav", "start": 0.47, "volume": 0.8},
            {"file": "whoosh.wav", "start": 4.0, "volume": 0.6}],
    "fx": {"progress_bar": True, "progress_color": "0xFACC15", "blur_cuts": [4.0]},
}


def _capture(monkeypatch):
    captured = {}

    def fake_build(**kw):
        captured.update(kw)
        return {"version": 1, "tracks": [], **kw}

    monkeypatch.setattr(pc, "build_timeline", fake_build)
    return captured


def test_reel_carries_montage_sfx_stickers_and_fx(monkeypatch, tmp_path):
    captured = _capture(monkeypatch)
    pc.compile_plan(PLAN, CM, "src.mp4", WORDS, base={"quality": "fast"},
                    out_dir=str(tmp_path), montage=MONTAGE)

    # 1) SFX actually reach the timeline — the whole point.
    assert [s["file"] for s in captured["sfx"]] == ["pop.wav", "whoosh.wav"]
    # 2) montage stickers ride ALONGSIDE the plan's keyword chips, never replacing them.
    kinds = sorted(g["gtype"] for g in captured["graphics"])
    assert kinds == ["keyword", "sticker"]
    # 3) motion FX + effects are carried on the base the renderer reads.
    assert captured["base"]["fx"]["progress_bar"] is True
    assert "smart_zoom" in captured["base"]["effects"]
    # 4) the Director plan's own art direction still WINS over the engine's default.
    assert captured["base"]["caption_style"] == "modern_dark"
    assert captured["music"]["mood"] == "upbeat"


def test_no_montage_keeps_the_director_path_unchanged(monkeypatch, tmp_path):
    """approve-plan (AI Director) passes no montage — behaviour must not shift."""
    captured = _capture(monkeypatch)
    pc.compile_plan(PLAN, CM, "src.mp4", WORDS, base={"quality": "fast"}, out_dir=str(tmp_path))
    assert captured["sfx"] == []
    assert all(g["gtype"] == "keyword" for g in captured["graphics"])
