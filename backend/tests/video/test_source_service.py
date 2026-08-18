"""Task 10 — VideoService: understand once → plan every output → render on demand.

Every test here is PURE: `build_understanding`, `plan_reels` and `WhisperTranscriber`
are monkeypatched, and `MoviePyComposer` is replaced with a fake that never touches
ffmpeg. `plan_compiler.compile_plan` and `timeline.build_timeline` run for REAL — they
are pure Python (no subprocess, no model, no network); the actual ffmpeg cut only ever
happens later, inside `VideoService._prepare_source` at render time, which this file
never calls.
"""
from __future__ import annotations

import asyncio
import os
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

import app.modules.video.service as service
from app.core.database import Base
from app.core.errors import BadRequestError, ForbiddenError, NotFoundError
from app.domain.ports.media import WordTiming
from app.infrastructure.models.video import VideoJob, VideoSource
from app.modules.video import reels as reels_module
from app.modules.video import timeline as tl_lib
from app.modules.video import understanding as understanding_module
from app.modules.video.service import VideoService


# ---------------------------------------------------------------------------
# The brief's given tests (verbatim)
# ---------------------------------------------------------------------------
def test_submit_render_only_accepts_planned_jobs(monkeypatch):
    svc = VideoService.__new__(VideoService)
    planned = VideoJob(id="j1", workspace_id="w", project_id="p", status="planned",
                       recipe={"mode": "timeline_render", "timeline": {}})
    done = VideoJob(id="j2", workspace_id="w", project_id="p", status="completed", recipe={})

    async def _get(ws, jid):
        return planned if jid == "j1" else done
    monkeypatch.setattr(svc, "get_scoped", _get)

    job = asyncio.run(svc.submit_render("w", "p", "j1"))
    assert job.status == "pending" and job.progress == 0
    with pytest.raises(BadRequestError):
        asyncio.run(svc.submit_render("w", "p", "j2"))


def test_outputs_put_the_full_montage_first():
    jobs = [VideoJob(id="r1", workspace_id="w", project_id="p", status="planned", kind="reel", recipe={}),
            VideoJob(id="f", workspace_id="w", project_id="p", status="planned", kind="full", recipe={}),
            VideoJob(id="r2", workspace_id="w", project_id="p", status="planned", kind="reel", recipe={})]
    assert [j.id for j in VideoService._order_outputs(jobs)] == ["f", "r1", "r2"]


# ---------------------------------------------------------------------------
# submit_source — pure, no real DB needed (get_scoped/add are monkeypatched)
# ---------------------------------------------------------------------------
class _FakeFile:
    def __init__(self, filename: str, data: bytes = b"video-bytes"):
        self.filename = filename
        self._data = data

    async def read(self) -> bytes:
        return self._data


def test_submit_source_rejects_unsupported_format(tmp_path, monkeypatch):
    monkeypatch.setattr(service.settings, "storage_dir", str(tmp_path))
    svc = VideoService.__new__(VideoService)

    async def _ok(ws, pid):
        return None
    svc.projects = type("P", (), {"get_scoped": staticmethod(_ok)})()

    with pytest.raises(BadRequestError):
        asyncio.run(svc.submit_source("w", "p", _FakeFile("clip.txt"), {}))


def test_submit_source_saves_the_file_and_stashes_params(tmp_path, monkeypatch):
    monkeypatch.setattr(service.settings, "storage_dir", str(tmp_path))
    svc = VideoService.__new__(VideoService)

    async def _ok(ws, pid):
        return None
    svc.projects = type("P", (), {"get_scoped": staticmethod(_ok)})()

    added = {}

    async def _add(entity):
        added["entity"] = entity
        return entity
    svc.sources = type("S", (), {"add": staticmethod(_add)})()

    opts = {"language": "ar", "goal": "بيع الكورس", "quality": "fast", "punch_in": 1.2,
            "effects": ["smart"], "reframe": True, "orientation": "cw"}
    source = asyncio.run(svc.submit_source("w", "p", _FakeFile("clip.mp4"), opts))

    assert source is added["entity"]
    assert source.status == "pending"
    assert source.language == "ar" and source.goal == "بيع الكورس"
    assert os.path.exists(source.path)
    assert source.understanding == {"params": {
        "quality": "fast", "punch_in": 1.2, "grade": True, "effects": ["smart"],
        "reframe": True, "orientation": "cw",
    }}


# ---------------------------------------------------------------------------
# _keep_clips_from_silences / _build_full_timeline — pure data shaping
# ---------------------------------------------------------------------------
def test_keep_clips_splits_around_silence_gaps():
    clips = VideoService._keep_clips_from_silences(
        "src.mp4", 30.0, [{"start": 10.0, "end": 12.0}])
    assert [(c["src_start"], c["src_end"]) for c in clips] == [(0.0, 10.0), (12.0, 30.0)]
    assert all(c["src"] == "src.mp4" for c in clips)


def test_keep_clips_with_no_silences_is_the_whole_file():
    clips = VideoService._keep_clips_from_silences("src.mp4", 20.0, [])
    assert clips == [{"src": "src.mp4", "src_start": 0.0, "src_end": 20.0}]


def test_offset_clips_computes_output_positions_from_order():
    clips = [{"src": "s.mp4", "src_start": 0.0, "src_end": 10.0},
             {"src": "s.mp4", "src_start": 12.0, "src_end": 30.0}]
    offs = VideoService._offset_clips(clips)
    assert [(c["out_start"], c["out_end"]) for c in offs] == [(0.0, 10.0), (10.0, 28.0)]


def test_remap_span_shifts_a_post_gap_time_and_drops_a_span_inside_the_gap():
    offs = VideoService._offset_clips([
        {"src": "s.mp4", "src_start": 0.0, "src_end": 10.0},
        {"src": "s.mp4", "src_start": 12.0, "src_end": 30.0}])
    assert VideoService._remap_span(15.0, 15.5, offs) == (13.0, 13.5)
    assert VideoService._remap_span(10.5, 11.0, offs) is None   # inside the removed silence


def test_build_full_timeline_video_track_has_no_trimmed_source_key():
    # C1 regression test: words BEFORE the silence gap keep their timing (shift=0,
    # so a bug here would slip past unnoticed); words AFTER it must land at their
    # POST-CUT time, not their original source time. `duration` must be the sum of
    # the kept clip lengths (28.0 = 10 + 18), not the source's 30.0.
    words = [
        {"word": "الاول", "start": 0.0, "end": 0.4}, {"word": "جزء", "start": 0.5, "end": 0.9},
        {"word": "قبل", "start": 1.0, "end": 1.4}, {"word": "السكوت", "start": 1.5, "end": 2.0},
        # after the removed silence [10.0, 12.0) — source time, well past it
        {"word": "بعد", "start": 15.0, "end": 15.4}, {"word": "السكوت", "start": 15.5, "end": 15.9},
        {"word": "مباشره", "start": 16.0, "end": 16.6},
    ]
    understanding = {
        "duration": 30.0,
        "speech": {"words": words, "segments": []},
        "audio": {"silences": [{"start": 10.0, "end": 12.0}]},
        "visual": {"scenes": [], "emotions": []},
    }
    tl = VideoService._build_full_timeline(
        understanding, "src.mp4",
        {"quality": "high", "punch_in": 1.5, "grade": True, "effects": ["smart"],
         "reframe": False, "orientation": "auto"})
    assert "trimmed_source" not in tl["base"]
    vids = tl_lib.track(tl, "video")
    assert [(v["src_start"], v["src_end"]) for v in vids] == [(0.0, 10.0), (12.0, 30.0)]
    assert tl["duration"] == 28.0                      # sum of kept clip lengths, not 30.0

    caps = tl_lib.track(tl, "caption")
    assert [c["text"] for c in caps] == ["الاول جزء قبل السكوت", "بعد السكوت مباشره"]
    assert caps[0]["start"] == 0.0 and caps[0]["end"] == 2.0        # before the gap: unshifted
    assert caps[1]["start"] == 13.0 and caps[1]["end"] == 14.6      # after the gap: shifted -2.0


def test_full_montage_restores_the_engine_and_remaps_its_cues():
    """I1: the full montage is the SAME rule-based engine _execute_caption_upload's
    auto-montage uses (keyword pops / semantic + emotion emoji / SFX / music / motion
    FX), not a bare captioned video — and every cue it places must stay within the
    CUT's output duration, because C1's remap dropped anything that landed inside the
    removed silence."""
    words, t = [], 0.0
    for w in ["السعر", "خصم", "كبير", "جدا", "اليوم"]:
        words.append({"word": w, "start": round(t, 2), "end": round(t + 0.4, 2)})
        t += 0.5
    t2 = 15.0
    for w in ["اشتري", "دلوقتي", "قبل", "خلاص", "العرض"]:
        words.append({"word": w, "start": round(t2, 2), "end": round(t2 + 0.4, 2)})
        t2 += 0.5
    understanding = {
        "duration": 30.0,
        "speech": {"words": words, "segments": []},
        "audio": {"emphasis_beats": [0.5, 16.0], "silences": [{"start": 3.0, "end": 12.0}]},
        "visual": {"scenes": [16.2], "emotions": []},
    }
    tl = VideoService._build_full_timeline(
        understanding, "src.mp4",
        {"quality": "high", "punch_in": 1.5, "grade": True, "effects": ["smart"],
         "reframe": False, "orientation": "auto"})

    graphics = tl_lib.track(tl, "graphic")
    sfx = tl_lib.track(tl, "sfx")
    music = tl_lib.track(tl, "music")
    assert graphics, "expected keyword-pop/sticker cues from the restored montage engine"
    assert sfx, "expected sfx cues from the restored montage engine"
    assert music and music[0]["mood"] in {"calm", "neutral", "upbeat"}
    assert tl["base"]["fx"].get("progress_bar") is True

    out_duration = tl["duration"]
    assert out_duration == pytest.approx(21.0)          # 30.0 - 9.0s removed silence
    for g in graphics:
        assert -1e-6 <= g["start"] <= out_duration
        assert -1e-6 <= g["end"] <= out_duration + 0.01
    for s in sfx:
        assert -1e-6 <= s["start"] <= out_duration


# ---------------------------------------------------------------------------
# run_source — real (in-memory sqlite) DB, everything AI-shaped mocked
# ---------------------------------------------------------------------------
class _FakeComposer:
    def _probe_video(self, path):
        return (90.0, 1080, 1920, 30.0)

    def extract_audio(self, src, dst):
        return dst


class _FakeWhisper:
    def __init__(self, *a, **kw):
        pass

    def transcribe(self, audio_path, language="ar"):
        return [WordTiming("hey", 0.0, 0.4), WordTiming("world", 0.5, 1.0)]


def _understanding(duration=90.0):
    return {
        "version": 1, "duration": duration, "language": "ar",
        "speech": {
            "words": [{"word": "hey", "start": 0.0, "end": 0.4}],
            "segments": [
                {"id": 0, "start": 0.0, "end": 40.0, "text": "seg0"},
                {"id": 1, "start": 40.0, "end": duration, "text": "seg1"},
            ],
        },
        "audio": {"emphasis_beats": [], "silences": [{"start": 40.0, "end": 42.0}]},
        "visual": {"scenes": [], "person_present": False, "emotions": [], "frames": []},
        "story": {"topics": [], "claims": [], "questions": [], "ctas": [], "chapters": [],
                  "hook_candidates": []},
        "layers_ok": {"speech": True, "audio": True, "visual": True, "frames": False, "story": False},
    }


def _reel_plans():
    return [{
        "title": "أقوى لحظة", "keep": [{"segment_id": 0, "reason": "hook"}],
        "hook": {"type": "spoken", "segment_id": 0, "text": "شايف كده"},
        "target_seconds": 30.0, "profile": "talk", "music_mood": "neutral",
        "caption_style": "bold_yellow", "emphasis_words": [], "chip_words": [],
        "why": "أقوى جزء في الفيديو",
    }]


def _make_session_factory():
    engine = create_async_engine("sqlite+aiosqlite://", future=True)
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False, autoflush=False)
    return engine, factory


async def _init_db(engine):
    from app.infrastructure import models  # noqa: F401 — register every model on Base.metadata
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)


async def _insert_source(factory, **overrides) -> str:
    kwargs = dict(workspace_id="w", project_id="p", path="", duration=0.0, language="ar",
                  goal="", status="pending", understanding={"params": {}})
    kwargs.update(overrides)
    async with factory() as session:
        source = VideoSource(**kwargs)
        session.add(source)
        await session.commit()
        await session.refresh(source)
        return source.id


def _patch_pipeline(monkeypatch, factory, tmp_path, understanding=None, reel_plans=None):
    monkeypatch.setattr(service, "AsyncSessionLocal", factory)
    monkeypatch.setattr(service.settings, "storage_dir", str(tmp_path / "storage"))
    monkeypatch.setattr(service, "MoviePyComposer", _FakeComposer)
    monkeypatch.setattr(service, "WhisperTranscriber", _FakeWhisper)
    monkeypatch.setattr(understanding_module, "build_understanding",
                         AsyncMock(return_value=understanding if understanding is not None else _understanding()))
    monkeypatch.setattr(reels_module, "plan_reels",
                         AsyncMock(return_value=reel_plans if reel_plans is not None else _reel_plans()))


async def _outputs_for(factory, source_id):
    async with factory() as session:
        src_row = await session.get(VideoSource, source_id)
        result = await session.execute(select(VideoJob).where(VideoJob.source_id == source_id))
        return src_row, list(result.scalars().all())


def _run_with_engine(engine, coro):
    """asyncio.run(coro), then dispose the in-memory engine's pooled connection —
    otherwise aiosqlite's worker thread outlives the event loop `asyncio.run` just
    closed and logs a spurious 'Event loop is closed' warning on GC."""
    try:
        return asyncio.run(coro)
    finally:
        asyncio.run(engine.dispose())


def test_run_source_plans_a_full_montage_and_a_reel(tmp_path, monkeypatch):
    src = tmp_path / "src.mp4"
    src.write_bytes(b"x")
    engine, factory = _make_session_factory()

    async def _go():
        await _init_db(engine)
        _patch_pipeline(monkeypatch, factory, tmp_path)
        source_id = await _insert_source(factory, path=str(src), goal="بيع الكورس")
        await VideoService.run_source(source_id)
        return await _outputs_for(factory, source_id)

    src_row, jobs = _run_with_engine(engine, _go())

    assert src_row.status == "ready" and src_row.progress == 100
    assert src_row.duration == 90.0
    assert src_row.understanding.get("layers_ok") == {
        "speech": True, "audio": True, "visual": True, "frames": False, "story": False}

    ordered = VideoService._order_outputs(jobs)
    assert [j.kind for j in ordered] == ["full", "reel"]
    for j in ordered:
        assert j.status == "planned"
        assert j.recipe["mode"] == "timeline_render"
        assert "timeline" in j.recipe

    full = ordered[0]
    assert full.title == "المونتاج الكامل"
    assert "trimmed_source" not in full.recipe["timeline"]["base"]
    vids = tl_lib.track(full.recipe["timeline"], "video")
    assert [(v["src_start"], v["src_end"]) for v in vids] == [(0.0, 40.0), (42.0, 90.0)]

    reel = ordered[1]
    assert reel.title == "أقوى لحظة"
    assert reel.hook_text == "شايف كده"
    assert reel.plan_reason == "أقوى جزء في الفيديو"


def test_run_source_still_produces_the_full_montage_when_no_reels_planned(tmp_path, monkeypatch):
    src = tmp_path / "src.mp4"
    src.write_bytes(b"x")
    engine, factory = _make_session_factory()

    async def _go():
        await _init_db(engine)
        _patch_pipeline(monkeypatch, factory, tmp_path, reel_plans=[])
        source_id = await _insert_source(factory, path=str(src))
        await VideoService.run_source(source_id)
        return await _outputs_for(factory, source_id)

    src_row, jobs = _run_with_engine(engine, _go())
    assert src_row.status == "ready"
    assert len(jobs) == 1 and jobs[0].kind == "full"


def test_run_source_skips_an_uncompileable_reel_but_keeps_the_full_montage(tmp_path, monkeypatch):
    src = tmp_path / "src.mp4"
    src.write_bytes(b"x")
    engine, factory = _make_session_factory()
    bad_plan = [{"title": "x", "keep": [{"segment_id": 999, "reason": "hook"}],
                "hook": {"type": "spoken", "segment_id": 999, "text": ""},
                "target_seconds": 20.0, "profile": "talk", "music_mood": "neutral",
                "caption_style": "bold_yellow", "emphasis_words": [], "chip_words": [], "why": ""}]

    async def _go():
        await _init_db(engine)
        _patch_pipeline(monkeypatch, factory, tmp_path, reel_plans=bad_plan)
        source_id = await _insert_source(factory, path=str(src))
        await VideoService.run_source(source_id)
        return await _outputs_for(factory, source_id)

    src_row, jobs = _run_with_engine(engine, _go())
    assert src_row.status == "ready"
    assert len(jobs) == 1 and jobs[0].kind == "full"   # the bad reel plan compiled to nothing


def test_run_source_a_non_compile_error_reel_does_not_cost_the_others(tmp_path, monkeypatch):
    """I2: compile_plan/_chips/build_timeline can raise something other than
    CompileError on a sufficiently malformed plan. That must still only drop the ONE
    reel — not the full montage, not the other reels, not the source itself."""
    from app.modules.video import plan_compiler as plan_compiler_module

    real_compile = plan_compiler_module.compile_plan

    def flaky_compile(plan, content_map, source_video, words, base, out_dir, **kw):
        if plan.get("title") == "boom":
            raise RuntimeError("simulated non-CompileError failure")
        return real_compile(plan, content_map, source_video, words, base, out_dir, **kw)

    src = tmp_path / "src.mp4"
    src.write_bytes(b"x")
    engine, factory = _make_session_factory()
    four_reels = [{
        "title": "boom" if i == 1 else f"reel {i}", "keep": [{"segment_id": 0, "reason": "hook"}],
        "hook": {"type": "spoken", "segment_id": 0, "text": ""}, "target_seconds": 20.0,
        "profile": "talk", "music_mood": "neutral", "caption_style": "bold_yellow",
        "emphasis_words": [], "chip_words": [], "why": "",
    } for i in range(4)]

    async def _go():
        await _init_db(engine)
        _patch_pipeline(monkeypatch, factory, tmp_path, reel_plans=four_reels)
        monkeypatch.setattr(plan_compiler_module, "compile_plan", flaky_compile)
        source_id = await _insert_source(factory, path=str(src))
        await VideoService.run_source(source_id)
        return await _outputs_for(factory, source_id)

    src_row, jobs = _run_with_engine(engine, _go())
    assert src_row.status == "ready"
    kinds = [j.kind for j in jobs]
    assert kinds.count("full") == 1
    assert kinds.count("reel") == 3                     # the "boom" reel was dropped, not the rest


def test_run_source_marks_the_source_failed_on_a_missing_file(tmp_path, monkeypatch):
    engine, factory = _make_session_factory()

    async def _go():
        await _init_db(engine)
        _patch_pipeline(monkeypatch, factory, tmp_path)
        source_id = await _insert_source(factory, path=str(tmp_path / "missing.mp4"))
        await VideoService.run_source(source_id)
        return await _outputs_for(factory, source_id)

    src_row, jobs = _run_with_engine(engine, _go())
    assert src_row.status == "failed"
    assert src_row.error
    assert jobs == []


def test_run_source_ignores_a_deleted_source_id(tmp_path, monkeypatch):
    engine, factory = _make_session_factory()

    async def _go():
        await _init_db(engine)
        _patch_pipeline(monkeypatch, factory, tmp_path)
        await VideoService.run_source("does-not-exist")  # must not raise
        async with factory() as session:
            jobs = list((await session.execute(select(VideoJob))).scalars().all())
            sources = list((await session.execute(select(VideoSource))).scalars().all())
        return jobs, sources

    jobs, sources = _run_with_engine(engine, _go())
    assert jobs == [] and sources == []                 # a true no-op, nothing was created


def test_run_source_preserves_submitted_params_after_understanding_overwrite(tmp_path, monkeypatch):
    """m1: run_source overwrites source.understanding with the real artifact, which has
    no `params` key of its own — the goal/language/base render params submit_source
    stashed there must survive that overwrite (merged in), or a retry would silently
    fall back to defaults."""
    src = tmp_path / "src.mp4"
    src.write_bytes(b"x")
    engine, factory = _make_session_factory()
    submitted_params = {"quality": "fast", "punch_in": 1.2, "grade": False,
                        "effects": ["zoom"], "reframe": True, "orientation": "cw"}

    async def _go():
        await _init_db(engine)
        _patch_pipeline(monkeypatch, factory, tmp_path)
        source_id = await _insert_source(factory, path=str(src),
                                         understanding={"params": submitted_params})
        await VideoService.run_source(source_id)
        return await _outputs_for(factory, source_id)

    src_row, _jobs = _run_with_engine(engine, _go())
    assert src_row.understanding.get("params") == submitted_params
    assert src_row.understanding.get("layers_ok")        # the real artifact is still there too


# ---------------------------------------------------------------------------
# list_outputs — tenant-checked, full montage first
# ---------------------------------------------------------------------------
def test_list_outputs_orders_and_checks_tenancy(monkeypatch):
    engine, factory = _make_session_factory()

    async def _go():
        await _init_db(engine)
        async with factory() as session:
            source = VideoSource(workspace_id="w", project_id="p", path="src.mp4",
                                 duration=10.0, language="ar", goal="", status="ready",
                                 understanding={})
            session.add(source)
            await session.commit()
            await session.refresh(source)
            sid = source.id
            session.add(VideoJob(workspace_id="w", project_id="p", source_id=sid,
                                 status="planned", kind="reel", recipe={}))
            session.add(VideoJob(workspace_id="w", project_id="p", source_id=sid,
                                 status="planned", kind="full", recipe={}))
            await session.commit()

        async with factory() as session:
            svc = VideoService(session)
            outputs = await svc.list_outputs("w", sid)
            with pytest.raises(ForbiddenError):
                await svc.list_outputs("other-workspace", sid)
            with pytest.raises(NotFoundError):
                await svc.list_outputs("w", "no-such-source")
        return outputs

    outputs = _run_with_engine(engine, _go())
    assert [o.kind for o in outputs] == ["full", "reel"]


def test_run_source_reels_carry_sfx_and_montage_polish(tmp_path, monkeypatch):
    """The regression this whole fix exists for: a reel used to compile to a bare cut
    + captions (`plan_compiler` hardcoded `sfx=[]`), so every reel shipped SILENT while
    the full montage beside it had the engine's SFX. Both must carry sound now."""
    src = tmp_path / "src.mp4"
    src.write_bytes(b"x")
    engine, factory = _make_session_factory()

    und = _understanding()
    # beats inside the kept segment (0-40s) -> the planner's whoosh cues
    und["audio"]["emphasis_beats"] = [5.0, 12.0, 20.0, 31.0]
    und["speech"]["words"] = [
        {"word": "النتيجة", "start": 5.0, "end": 5.6},
        {"word": "مذهلة", "start": 12.0, "end": 12.7},
        {"word": "بسرعة", "start": 20.0, "end": 20.6},
        {"word": "خلاص", "start": 31.0, "end": 31.5},
    ]

    async def _go():
        await _init_db(engine)
        _patch_pipeline(monkeypatch, factory, tmp_path, understanding=und)
        source_id = await _insert_source(factory, path=str(src))
        await VideoService.run_source(source_id)
        return await _outputs_for(factory, source_id)

    _src_row, jobs = _run_with_engine(engine, _go())
    by_kind = {j.kind: j for j in jobs}
    assert "reel" in by_kind, "the reel plan must still compile"

    reel_sfx = tl_lib.track(by_kind["reel"].recipe["timeline"], "sfx")
    assert reel_sfx, "a reel must carry the montage engine's SFX, not ship silent"
    # every cue lands inside the reel's own (shorter) timeline, never source time
    reel_dur = by_kind["reel"].recipe["timeline"]["base"]["duration"]
    assert all(0.0 <= float(c["start"]) <= reel_dur for c in reel_sfx)
    # and the full montage still has its own — the fix added, it did not move
    assert tl_lib.track(by_kind["full"].recipe["timeline"], "sfx")
