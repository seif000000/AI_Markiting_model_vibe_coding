# backend/tests/video/test_understanding.py
import asyncio
import app.modules.video.understanding as U

WORDS = [{"word": "أهلا", "start": 0.0, "end": 0.4}, {"word": "بيكو.", "start": 0.5, "end": 0.9},
         {"word": "النهارده", "start": 3.0, "end": 3.5}, {"word": "درس.", "start": 3.6, "end": 4.0}]

def test_keyframe_times_prefers_scenes_and_highlights_then_pads():
    ts = U.keyframe_times(scenes=[10.0], highlights=[{"t": 25.0, "score": 9.0}],
                          duration=60.0, n=6)
    assert 10.4 in ts and 25.0 in ts
    assert len(ts) == 6 and ts == sorted(ts)
    assert all(b - a >= 1.0 for a, b in zip(ts, ts[1:]))

def test_keyframe_times_handles_zero_duration():
    assert U.keyframe_times([], [], 0.0, 8) == []

def _run(**kw):
    return asyncio.run(U.build_understanding("src.mp4", 4.5, WORDS, **kw))

def test_all_layers_failing_still_returns_a_usable_artifact(monkeypatch):
    for name in ("_scenes", "_persons", "_highlights", "_emotions", "_beats"):
        monkeypatch.setattr(U, name, lambda *a, **k: (_ for _ in ()).throw(RuntimeError("nope")))
    monkeypatch.setattr(U, "get_captioner", lambda: None)
    monkeypatch.setattr(U, "_story", _fail_async)
    u = _run()
    assert u["duration"] == 4.5 and u["language"] == "ar"
    assert u["version"] == 1
    assert [s["id"] for s in u["speech"]["segments"]] == [0, 1]      # speech always survives
    assert u["layers_ok"] == {"speech": True, "audio": False, "visual": False,
                              "frames": False, "story": False}
    assert u["visual"]["frames"] == [] and u["story"] == {}
    # a failed layer still degrades to a SCHEMA-USABLE default, not a missing key
    assert u["audio"] == {"emphasis_beats": [], "silences": []}
    assert u["visual"]["scenes"] == [] and u["visual"]["person_present"] is False
    assert u["visual"]["emotions"] == []

def test_frames_layer_records_captioner_output(monkeypatch):
    class Cap:
        name = "stub"
        unloaded = False
        def caption_frames(self, path, times):
            return [{"t": t, "caption": "man at a whiteboard", "objects": ["person"]} for t in times]
        def unload(self):
            Cap.unloaded = True
    monkeypatch.setattr(U, "get_captioner", lambda: Cap())
    monkeypatch.setattr(U, "_scenes", lambda p: [2.0])
    monkeypatch.setattr(U, "_story", _fail_async)
    u = _run()
    assert u["layers_ok"]["frames"] is True
    assert u["visual"]["frames"][0]["caption"] == "man at a whiteboard"
    assert Cap.unloaded is True                    # VRAM released after the pass

def test_story_layer_parsed_from_the_gateway(monkeypatch):
    class _Res:
        text = ('{"topics":["الجرامر"],"claims":[],"questions":[],"ctas":[],'
                '"chapters":[{"start":0,"end":4.5,"title":"مقدمة"}],'
                '"hook_candidates":[{"segment_id":1,"why":"أقوى جملة","score":0.9}]}')
    class _GW:
        async def prompt(self, user, system=None, temperature=0.3):
            return _Res()
    monkeypatch.setattr(U, "get_llm_gateway", lambda: _GW())
    monkeypatch.setattr(U, "get_captioner", lambda: None)
    # keep this test fast and environment-independent: no real ffmpeg/OpenCV calls
    monkeypatch.setattr(U, "_beats", lambda *a, **k: [])
    monkeypatch.setattr(U, "_scenes", lambda *a, **k: [])
    monkeypatch.setattr(U, "_persons", lambda *a, **k: {"present": False})
    monkeypatch.setattr(U, "_emotions", lambda *a, **k: [])
    u = _run()
    assert u["layers_ok"]["story"] is True
    assert u["story"]["hook_candidates"][0]["segment_id"] == 1


def test_story_layer_empty_words_returns_schema_shaped_empty_story():
    """A silent/music-only clip has no transcript segments; the story layer must
    still come back layers_ok=True with the full six-key EMPTY shape rather than
    `{}`, so a downstream `story["hook_candidates"]` read can never KeyError (I1)."""
    u = asyncio.run(U.build_understanding("src.mp4", 4.5, []))
    assert u["layers_ok"]["story"] is True
    assert u["story"] == {"topics": [], "claims": [], "questions": [], "ctas": [],
                          "chapters": [], "hook_candidates": []}


def test_frames_unload_runs_even_when_captioning_raises(monkeypatch):
    """The 8 GB VRAM budget requires unload() unconditionally — including on the
    path where caption_frames() itself blows up, not just the happy path."""
    class BoomCap:
        name = "boom"
        unloaded = False
        def caption_frames(self, path, times):
            raise RuntimeError("OOM")
        def unload(self):
            BoomCap.unloaded = True
    monkeypatch.setattr(U, "get_captioner", lambda: BoomCap())
    monkeypatch.setattr(U, "_scenes", lambda p: [2.0])  # so keyframe_times() is non-empty
    monkeypatch.setattr(U, "_story", _fail_async)
    u = _run()
    assert u["layers_ok"]["frames"] is False
    assert u["visual"]["frames"] == []
    assert BoomCap.unloaded is True

async def _fail_async(*a, **k):
    raise RuntimeError("no key")
