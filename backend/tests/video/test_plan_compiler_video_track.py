import app.modules.video.plan_compiler as pc
from app.modules.video import timeline as tl

CM = {"duration": 20.0, "language": "ar", "segments": [
    {"id": 0, "start": 0.0, "end": 4.0, "text": "مقدمة"},
    {"id": 1, "start": 4.0, "end": 8.0, "text": "نتيجة"}]}
PLAN = {"keep": [{"segment_id": 1, "reason": "أقوى ادعاء"}, {"segment_id": 0, "reason": "تأسيس"}],
        "hook_segment_id": 1, "caption_style": "modern_dark", "music_mood": "upbeat",
        "chip_words": ["نتيجة"], "emphasis_words": []}
WORDS = [{"word": "نتيجة", "start": 5.0, "end": 5.5}, {"word": "مقدمة", "start": 1.0, "end": 1.4}]

def test_compile_plan_writes_a_video_track_and_never_cuts(monkeypatch, tmp_path):
    def _boom(*a, **k):
        raise AssertionError("compile_plan must NOT invoke ffmpeg any more")
    monkeypatch.setattr(pc, "_ffmpeg_cut_concat", _boom)
    res = pc.compile_plan(PLAN, CM, "src.mp4", WORDS,
                          base={"quality": "fast"}, out_dir=str(tmp_path))
    assert "cut_video" not in res
    vids = tl.track(res["timeline"], "video")
    assert [(v["src_start"], v["src_end"]) for v in vids] == [(4.0, 8.0), (0.0, 4.0)]
    assert vids[0]["out_start"] == 0.0 and vids[1]["out_start"] == 4.0
    assert vids[0]["reason"] == "أقوى ادعاء"
    assert res["timeline"]["duration"] == 8.0
    assert res["timeline"]["base"]["source_video"] == "src.mp4"   # ORIGINAL, not a cut file
    assert [w["word"] for w in res["words"]] == ["نتيجة", "مقدمة"]

def test_compile_plan_raises_on_empty_keep(tmp_path):
    import pytest
    with pytest.raises(pc.CompileError):
        pc.compile_plan({"keep": [{"segment_id": 99}]}, CM, "src.mp4", WORDS, {}, str(tmp_path))
