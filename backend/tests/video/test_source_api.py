"""Task 11 — API surface: /sources (understand once → plan) + /jobs/{id}/render
(render a planned output on demand). Every handler here is called DIRECTLY (no
TestClient / real app / DB) with a stubbed VideoService, so these tests are pure —
no network, no ffmpeg, no real uploads — while still exercising the actual route
bodies: which service method they call, with what args, which auth dependency
guards them, and that the response matches the declared schema.
"""
from __future__ import annotations

import asyncio
import inspect

import pytest
from fastapi import BackgroundTasks, Response

from app.core.security import Role
from app.infrastructure.models.video import VideoJob, VideoSource
from app.modules.auth.deps import AuthContext, get_current_context
from app.modules.video import router as router_module
from app.modules.video import schemas
from app.modules.video.router import router


# ---------------------------------------------------------------------------
# The brief's given tests (verbatim)
# ---------------------------------------------------------------------------
def test_schemas_exist():
    schemas.VideoSourceOut(id="s", project_id="p", status="ready", stage=None,
                           progress=100, error=None, duration=12.0, goal="", layers_ok={"speech": True})
    assert "kind" in schemas.VideoOutputOut.model_fields


def test_routes_registered():
    paths = {(r.path, tuple(sorted(r.methods))) for r in router.routes}
    flat = {p for p, _ in paths}
    assert any(p.endswith("/sources") for p in flat)
    assert any(p.endswith("/sources/{source_id}") for p in flat)
    assert any(p.endswith("/sources/{source_id}/outputs") for p in flat)
    assert any(p.endswith("/jobs/{job_id}/render") for p in flat)


# ---------------------------------------------------------------------------
# Helpers shared by the handler-exercising tests below
# ---------------------------------------------------------------------------
class _FakeDB:
    def __init__(self):
        self.committed = False

    async def commit(self):
        self.committed = True


class _FakeFile:
    filename = "clip.mp4"

    async def read(self) -> bytes:
        return b"video-bytes"


def _dep(fn, name):
    """The Depends(...) callable bound to a handler parameter, so we can assert
    which auth guard actually gates a route without spinning up a real app."""
    return inspect.signature(fn).parameters[name].default.dependency


def _ctx(role=Role.EDITOR):
    return AuthContext(user=None, workspace_id="w", role=role)


# ---------------------------------------------------------------------------
# Auth wiring — writes must be role-gated, reads must use get_current_context.
# A route registered but wired to the wrong dependency would pass the brief's
# thin "is it registered" test but fail these.
# ---------------------------------------------------------------------------
def test_create_source_and_render_are_role_gated():
    assert _dep(router_module.create_video_source, "ctx") is not get_current_context
    assert _dep(router_module.render_planned_output, "ctx") is not get_current_context


def test_get_source_and_list_outputs_use_get_current_context():
    assert _dep(router_module.get_video_source, "ctx") is get_current_context
    assert _dep(router_module.list_video_source_outputs, "ctx") is get_current_context


# ---------------------------------------------------------------------------
# POST /sources → submit_source + background run_source, and it must NOT leak
# the full understanding artifact — only layers_ok, derived.
# ---------------------------------------------------------------------------
def test_create_video_source_wires_submit_source_and_run_source(monkeypatch):
    source = VideoSource(id="s1", workspace_id="w", project_id="p", path="x.mp4",
                         duration=0.0, language="ar", goal="بيع الكورس", status="pending",
                         stage="في الانتظار", progress=0,
                         understanding={"params": {"quality": "high"}, "layers_ok": {"speech": True}})
    calls = {}

    class _Svc:
        def __init__(self, db):
            calls["db"] = db

        async def submit_source(self, workspace_id, project_id, file, opts):
            calls["submit_source"] = (workspace_id, project_id, file, opts)
            return source

        run_source = staticmethod(lambda source_id: calls.setdefault("run_source_id", source_id))

    monkeypatch.setattr(router_module, "VideoService", _Svc)
    db = _FakeDB()
    background = BackgroundTasks()
    response = Response()

    out = asyncio.run(router_module.create_video_source(
        project_id="p", background=background, response=response,
        file=_FakeFile(), goal="بيع الكورس", language="ar", style="modern_dark",
        reframe=True, orientation="cw", quality="fast", music=False,
        ctx=_ctx(), db=db,
    ))

    workspace_id, project_id, file, opts = calls["submit_source"]
    assert workspace_id == "w" and project_id == "p" and file is not None
    assert opts == {
        "goal": "بيع الكورس", "language": "ar", "style": "modern_dark",
        "reframe": True, "orientation": "cw", "quality": "fast", "music": False,
    }
    assert db.committed is True
    assert len(background.tasks) == 1
    assert background.tasks[0].func is _Svc.run_source
    assert background.tasks[0].args == ("s1",)
    assert response.headers["Location"].endswith("/sources/s1")

    # Response shape matches VideoSourceOut, and only layers_ok crossed the wire —
    # never the full (large) `understanding` artifact.
    assert isinstance(out, schemas.VideoSourceOut)
    assert out.id == "s1" and out.status == "pending" and out.goal == "بيع الكورس"
    assert out.layers_ok == {"speech": True}
    assert not hasattr(out, "understanding")


# ---------------------------------------------------------------------------
# GET /sources/{id} → get_source, and layers_ok defaults to {} when
# `understanding` is None (before run_source has ever executed).
# ---------------------------------------------------------------------------
def test_get_video_source_derives_layers_ok_and_defaults_when_understanding_is_none(monkeypatch):
    source = VideoSource(id="s2", workspace_id="w", project_id="p", path="x.mp4",
                         duration=42.0, language="ar", goal="", status="pending",
                         stage="بيفهم الفيديو", progress=10, understanding=None)
    calls = {}

    class _Svc:
        def __init__(self, db):
            pass

        async def get_source(self, workspace_id, source_id):
            calls["args"] = (workspace_id, source_id)
            return source

    monkeypatch.setattr(router_module, "VideoService", _Svc)

    out = asyncio.run(router_module.get_video_source(
        project_id="p", source_id="s2", ctx=_ctx(), db=_FakeDB(),
    ))

    assert calls["args"] == ("w", "s2")
    assert isinstance(out, schemas.VideoSourceOut)
    assert out.duration == 42.0 and out.progress == 10
    assert out.layers_ok == {}                # understanding was None → default, not a crash


# ---------------------------------------------------------------------------
# GET /sources/{id}/outputs → list_outputs, shape matches VideoOutputOut.
# ---------------------------------------------------------------------------
def test_list_video_source_outputs_wires_list_outputs_and_matches_schema(monkeypatch):
    full = VideoJob(id="f1", workspace_id="w", project_id="p", source_id="s3",
                    status="planned", progress=0, kind="full", title="المونتاج الكامل", recipe={})
    reel = VideoJob(id="r1", workspace_id="w", project_id="p", source_id="s3",
                    status="planned", progress=0, kind="reel", title="أقوى لحظة",
                    hook_text="شايف كده", plan_reason="أقوى جزء", recipe={})
    calls = {}

    class _Svc:
        def __init__(self, db):
            pass

        async def list_outputs(self, workspace_id, source_id):
            calls["args"] = (workspace_id, source_id)
            return [full, reel]

    monkeypatch.setattr(router_module, "VideoService", _Svc)

    out = asyncio.run(router_module.list_video_source_outputs(
        project_id="p", source_id="s3", ctx=_ctx(), db=_FakeDB(),
    ))

    assert calls["args"] == ("w", "s3")
    assert out == [full, reel]
    # Every item must validate against VideoOutputOut (the response_model) — a
    # wrong service call could return jobs missing kind/hook_text/plan_reason.
    validated = [schemas.VideoOutputOut.model_validate(j, from_attributes=True) for j in out]
    assert [v.kind for v in validated] == ["full", "reel"]
    assert validated[1].hook_text == "شايف كده" and validated[1].plan_reason == "أقوى جزء"


# ---------------------------------------------------------------------------
# POST /jobs/{id}/render → submit_render + background run_job.
# ---------------------------------------------------------------------------
def test_render_planned_output_wires_submit_render_and_run_job(monkeypatch):
    job = VideoJob(id="j1", workspace_id="w", project_id="p", source_id="s4",
                   status="pending", kind="reel", recipe={"mode": "timeline_render"})
    calls = {}

    class _Svc:
        def __init__(self, db):
            pass

        async def submit_render(self, workspace_id, project_id, job_id):
            calls["submit_render"] = (workspace_id, project_id, job_id)
            return job

        run_job = staticmethod(lambda job_id: calls.setdefault("run_job_id", job_id))

    monkeypatch.setattr(router_module, "VideoService", _Svc)
    db = _FakeDB()
    background = BackgroundTasks()
    response = Response()

    out = asyncio.run(router_module.render_planned_output(
        project_id="p", job_id="j1", background=background, response=response,
        ctx=_ctx(), db=db,
    ))

    assert calls["submit_render"] == ("w", "p", "j1")
    assert db.committed is True
    assert len(background.tasks) == 1
    assert background.tasks[0].func is _Svc.run_job
    assert background.tasks[0].args == ("j1",)
    assert response.headers["Location"].endswith("/jobs/j1")
    assert out is job
