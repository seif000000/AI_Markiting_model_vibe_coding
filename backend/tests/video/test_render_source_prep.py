import os
import app.modules.video.service as service
from app.modules.video import timeline as tl
from app.modules.video.service import VideoService

def _tl(vclips):
    return tl.normalize({"duration": 0.0, "base": {"source_video": "src.mp4"},
                         "tracks": [{"kind": "video", "clips": vclips}]})

def test_legacy_timeline_uses_the_source_untouched(tmp_path):
    legacy = tl.normalize({"duration": 9.0, "base": {"source_video": "src.mp4"}, "tracks": []})
    assert VideoService._prepare_source(legacy, str(tmp_path)) == "src.mp4"

def test_cut_is_cached_by_video_track_hash(monkeypatch, tmp_path):
    calls = []
    def fake_cut(ordered, source, out_path):
        calls.append(out_path)
        open(out_path, "wb").write(b"x")
        return out_path
    monkeypatch.setattr(service, "_ffmpeg_cut_concat", fake_cut)
    t = _tl([{"src_start": 0.0, "src_end": 2.0}, {"src_start": 8.0, "src_end": 10.0}])
    first = VideoService._prepare_source(t, str(tmp_path))
    second = VideoService._prepare_source(t, str(tmp_path))
    assert first == second and os.path.exists(first)
    assert len(calls) == 1                       # second call hit the cache

def test_a_different_cut_gets_a_different_file(monkeypatch, tmp_path):
    monkeypatch.setattr(service, "_ffmpeg_cut_concat",
                        lambda o, s, p: (open(p, "wb").write(b"x"), p)[1])
    a = VideoService._prepare_source(_tl([{"src_start": 0.0, "src_end": 2.0}]), str(tmp_path))
    b = VideoService._prepare_source(_tl([{"src_start": 3.0, "src_end": 5.0}]), str(tmp_path))
    assert a != b
