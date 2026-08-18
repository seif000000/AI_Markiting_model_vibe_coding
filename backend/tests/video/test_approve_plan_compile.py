"""VideoService._compile_approved_plan — the data-only compile step approve_plan runs
inline (Task 4, fix round 1, finding I1).

The render must never be lost to a bad LLM plan: if the plan's kept segment_ids don't
exist in the content map, plan_compiler.compile_plan raises CompileError (ordered_segments
returns []). Rather than surfacing that as a 400 on approve (stranding the user, and — if
a regenerate afterwards also fails — looping forever per _execute_director_replan), the
recipe must fall back to the ORIGINAL rule-based caption_upload path so the background
job that the router schedules right after approve_plan still produces a video.
"""
import os

import pytest

from app.core.errors import BadRequestError
from app.modules.video.service import VideoService


def _recipe(src, **overrides):
    base = {
        "plan": {"keep": [{"segment_id": 999}]},  # doesn't exist in the content map below
        "content_map": {"duration": 2.0, "language": "ar",
                         "segments": [{"id": 0, "start": 0.0, "end": 2.0, "text": "hi"}]},
        "source_video": src,
        "words_data": [],
    }
    base.update(overrides)
    return base


def test_uncompileable_plan_falls_back_to_the_rule_based_montage(tmp_path):
    src = tmp_path / "src.mp4"
    src.write_bytes(b"x")
    recipe = _recipe(str(src))
    out = VideoService._compile_approved_plan(recipe, "job1")
    # never a 400 raised, and the recipe lands on a mode that WILL render something
    assert out["mode"] == "caption_upload"
    assert out["director"] is False
    assert out["plan_approved"] is False
    assert "timeline" not in out          # nothing was compiled — caption_upload rebuilds it


def test_a_compileable_plan_produces_a_timeline_render(tmp_path):
    src = tmp_path / "src.mp4"
    src.write_bytes(b"x")
    recipe = _recipe(str(src), plan={"keep": [{"segment_id": 0}]})  # a real, matching id
    out = VideoService._compile_approved_plan(recipe, "job2")
    assert out["mode"] == "timeline_render"
    assert out["plan_approved"] is True
    assert "timeline" in out


def test_missing_source_video_raises_instead_of_falling_back(tmp_path):
    # A data-integrity problem (nothing to cut, nothing to fall back to either) is the
    # one case still worth failing outright.
    recipe = _recipe(str(tmp_path / "does_not_exist.mp4"))
    with pytest.raises(BadRequestError):
        VideoService._compile_approved_plan(recipe, "job3")
