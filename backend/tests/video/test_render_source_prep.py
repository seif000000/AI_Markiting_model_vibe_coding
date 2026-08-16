import asyncio
import os
import pytest
import app.modules.video.service as service
from app.core.errors import BadRequestError
from app.infrastructure.models.video import VideoJob
from app.modules.video import timeline as tl
from app.modules.video.service import VideoService

def _tl(vclips, caption_clips=None):
    tracks = [{"kind": "video", "clips": vclips}]
    if caption_clips is not None:
        tracks.append({"kind": "caption", "clips": caption_clips})
    return tl.normalize({"duration": 0.0, "base": {"source_video": "src.mp4"},
                         "tracks": tracks})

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

def test_failed_cut_leaves_no_cache_file_behind(monkeypatch, tmp_path):
    # Simulate a cut that gets far enough to write a truncated file before it dies
    # (killed process / OOM mid-concat) — the cache must not treat that as a hit.
    def dies_after_partial_write(ordered, source, out_path):
        open(out_path, "wb").write(b"truncated")
        raise RuntimeError("ffmpeg killed mid-concat")
    monkeypatch.setattr(service, "_ffmpeg_cut_concat", dies_after_partial_write)
    t = _tl([{"src_start": 0.0, "src_end": 2.0}])
    with pytest.raises(RuntimeError):
        VideoService._prepare_source(t, str(tmp_path))
    leftovers = os.listdir(str(tmp_path))
    assert leftovers == []          # no cut_<hash>.mp4 AND no .part sidecar left behind

def test_caption_only_edit_reuses_the_cached_cut(monkeypatch, tmp_path):
    calls = []
    def fake_cut(ordered, source, out_path):
        calls.append(out_path)
        open(out_path, "wb").write(b"x")
        return out_path
    monkeypatch.setattr(service, "_ffmpeg_cut_concat", fake_cut)
    vclips = [{"src_start": 0.0, "src_end": 2.0}, {"src_start": 8.0, "src_end": 10.0}]
    t1 = _tl(vclips, caption_clips=[{"start": 0.0, "end": 1.0, "text": "hello"}])
    t2 = _tl(vclips, caption_clips=[{"start": 0.0, "end": 1.0, "text": "a totally different caption"}])
    a = VideoService._prepare_source(t1, str(tmp_path))
    b = VideoService._prepare_source(t2, str(tmp_path))
    assert a == b and os.path.exists(a)
    assert len(calls) == 1          # the encoder ran once — the caption edit hit the cache


class _FakeSession:
    async def commit(self):
        pass


def test_explicit_video_track_cut_failure_fails_the_render_not_a_silent_fallback(monkeypatch, tmp_path):
    # Founder ruling (2026-08-16): a timeline WITH a video track whose cut fails must
    # FAIL the job, never silently render the untouched original — its captions are
    # timed for the cut's output space, so the original would be a wrong (but
    # publishable-looking) video. This must raise BEFORE any composer/render work runs.
    monkeypatch.setattr(service.settings, "storage_dir", str(tmp_path))

    def boom(ordered, source, out_path):
        raise RuntimeError("ffmpeg exploded")
    monkeypatch.setattr(service, "_ffmpeg_cut_concat", boom)

    timeline = _tl([{"src_start": 0.0, "src_end": 2.0}])
    job = VideoJob(id="job1", recipe={"timeline": timeline})

    async def _run():
        with pytest.raises(BadRequestError):
            await VideoService._execute_timeline_render(_FakeSession(), None, job)

    asyncio.run(_run())
