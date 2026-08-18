from app.modules.video import timeline as tl

BASE = {"source_video": "src.mp4"}

def test_norm_video_recomputes_offsets_and_drops_tiny():
    clips = [
        {"src": "a.mp4", "src_start": 10.0, "src_end": 14.0, "out_start": 99.0, "out_end": 99.0},
        {"src_start": 0.0, "src_end": 0.05},                      # too short → dropped
        {"src_start": 2.0, "src_end": 5.0, "reason": "setup"},    # inherits default src
    ]
    out = tl._norm_video(clips, "src.mp4")
    assert [c["src"] for c in out] == ["a.mp4", "src.mp4"]
    assert out[0]["out_start"] == 0.0 and out[0]["out_end"] == 4.0   # offsets ignored, recomputed
    assert out[1]["out_start"] == 4.0 and out[1]["out_end"] == 7.0
    assert out[1]["reason"] == "setup"

def test_normalize_duration_comes_from_video_track():
    raw = {"duration": 999.0, "base": BASE, "tracks": [
        {"kind": "video", "clips": [{"src_start": 0.0, "src_end": 4.0},
                                    {"src_start": 10.0, "src_end": 16.0}]},
        {"kind": "caption", "clips": [{"start": 1.0, "end": 2.0, "text": "hi"}]},
    ]}
    norm = tl.normalize(raw)
    assert norm["duration"] == 10.0                    # 4 + 6, not 999
    assert norm["tracks"][0]["kind"] == "video"
    assert len(tl.track(norm, "video")) == 2

def test_video_clips_backcompat_for_legacy_timeline():
    legacy = tl.normalize({"duration": 12.5, "base": BASE, "tracks": [
        {"kind": "caption", "clips": []}]})
    vc = tl.video_clips(legacy)
    assert len(vc) == 1
    assert vc[0] == {"src": "src.mp4", "src_start": 0.0, "src_end": 12.5,
                     "out_start": 0.0, "out_end": 12.5}

def test_video_clips_returns_empty_when_no_source():
    assert tl.video_clips({"duration": 0.0, "base": {}, "tracks": []}) == []
