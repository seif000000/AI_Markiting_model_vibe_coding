"""Tests for plan_compiler.compile_plan wiring (AI Director Task 6)."""
import app.modules.video.plan_compiler as pc

CM = {"duration": 20.0, "language": "ar", "segments": [
    {"id": 0, "start": 0.0, "end": 4.0, "text": "مقدمة"},
    {"id": 1, "start": 4.0, "end": 8.0, "text": "نتيجة"}]}
PLAN = {"keep": [{"segment_id": 1}, {"segment_id": 0}], "hook_segment_id": 1,
        "caption_style": "modern_dark", "music_mood": "upbeat",
        "chip_words": ["نتيجة"], "emphasis_words": []}
WORDS = [{"word": "نتيجة", "start": 5.0, "end": 5.5}, {"word": "مقدمة", "start": 1.0, "end": 1.4}]


def test_compile_plan_wires_timeline(monkeypatch, tmp_path):
    def _boom(*a, **k):
        raise AssertionError("compile_plan must NOT invoke ffmpeg any more")
    monkeypatch.setattr(pc, "_ffmpeg_cut_concat", _boom)  # never called: the cut is data now
    captured = {}

    def fake_build(**kw):
        captured.update(kw)
        return {"version": 1, "tracks": [], **kw}

    monkeypatch.setattr(pc, "build_timeline", fake_build)
    res = pc.compile_plan(PLAN, CM, "src.mp4", WORDS, base={"quality": "fast"}, out_dir=str(tmp_path))
    assert "cut_video" not in res
    assert res["timeline"]["base"]["caption_style"] == "modern_dark"
    assert res["timeline"]["base"]["source_video"] == "src.mp4"   # ORIGINAL, never a cut file
    assert abs(captured["duration"] - 8.0) < 1e-6                 # 2 kept * 4s
    # the video track carries the cut itself, hook-first
    assert [(v["src"], v["src_start"], v["src_end"]) for v in captured["video"]] == \
        [("src.mp4", 4.0, 8.0), ("src.mp4", 0.0, 4.0)]
    chips = [g for g in captured["graphics"] if g["gtype"] == "keyword"]
    assert chips and chips[0]["text"] == "نتيجة" and abs(chips[0]["start"] - 1.0) < 1e-6
    assert [w["word"] for w in res["words"]] == ["نتيجة", "مقدمة"]  # hook-first order
