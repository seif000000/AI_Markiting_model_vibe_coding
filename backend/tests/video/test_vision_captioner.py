import app.providers.vision as vision


def test_factory_returns_none_when_disabled(monkeypatch):
    monkeypatch.setenv("VISION_CAPTIONER", "none")
    assert vision.get_captioner() is None


def test_factory_returns_none_when_deps_missing(monkeypatch):
    monkeypatch.setenv("VISION_CAPTIONER", "florence")
    monkeypatch.setattr(vision, "_load_florence", lambda: (_ for _ in ()).throw(ImportError("no torch")))
    assert vision.get_captioner() is None          # never raises


def test_port_shape_is_satisfied_by_a_stub():
    from app.domain.ports.media import VisionCaptioner

    class Stub:
        name = "stub"
        def caption_frames(self, video_path, times):
            return [{"t": t, "caption": "a person talking", "objects": ["person"]} for t in times]
        def unload(self):
            pass

    assert isinstance(Stub(), VisionCaptioner)
    assert Stub().caption_frames("x.mp4", [1.0])[0]["objects"] == ["person"]
