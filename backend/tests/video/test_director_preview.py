"""Tests for VideoService._director_preview outline (AI Director Task 9)."""
import app.modules.video.service as service

CM = {"duration": 20.0, "language": "ar", "segments": [
    {"id": 0, "start": 0.0, "end": 4.0, "text": "مقدمة"},
    {"id": 1, "start": 4.0, "end": 8.0, "text": "النتيجة المهمة"},
    {"id": 2, "start": 8.0, "end": 12.0, "text": "خاتمة"}]}
PLAN = {"keep": [{"segment_id": 1}, {"segment_id": 0}], "hook_segment_id": 1,
        "target_seconds": 58, "reasoning": "hook first then setup"}


def test_preview_outline(monkeypatch):
    # force no thumbnails → assert the outline is still built and never raises
    monkeypatch.setattr(service.VideoService, "_extract_thumb",
                        staticmethod(lambda *a, **k: None))
    prev = service.VideoService._director_preview("src.mp4", PLAN, CM, "/tmp/x")
    assert prev["target_seconds"] == 58
    assert prev["reasoning"] == "hook first then setup"
    assert [o["segment_id"] for o in prev["outline"]] == [1, 0]   # hook first
    assert prev["outline"][0]["text"] == "النتيجة المهمة"
    assert prev["thumbnails"] == []
