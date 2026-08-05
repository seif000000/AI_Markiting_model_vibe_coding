"""Tests for Director API surface — schemas + approve-plan route (Task 7)."""
from app.modules.video import schemas


def test_schemas_exist():
    g = schemas.DirectorGoal(goal="promo", length_hint=30)
    assert g.goal == "promo" and g.length_hint == 30
    a = schemas.ApprovePlanRequest(length_hint=60, regenerate=True)
    assert a.length_hint == 60 and a.regenerate is True


def test_approve_plan_route_registered():
    from app.modules.video.router import router
    paths = {r.path for r in router.routes}
    assert any(p.endswith("/approve-plan") for p in paths)


def test_upload_accepts_goal_field():
    import inspect
    from app.modules.video.router import upload_video_for_captions
    params = inspect.signature(upload_video_for_captions).parameters
    assert "goal" in params and "length_hint" in params
