# backend/tests/video/test_ripple.py
from app.modules.video import ripple as rp
from app.modules.video import timeline as tl

SRC = "src.mp4"

def _tl(vclips, caps=(), gfx=()):
    return tl.normalize({
        "duration": 0.0, "base": {"source_video": SRC},
        "tracks": [
            {"kind": "video", "clips": list(vclips)},
            {"kind": "caption", "clips": [{"start": s, "end": e, "text": t} for s, e, t in caps]},
            {"kind": "graphic", "clips": [{"gtype": "sticker", "file": "fire",
                                           "start": s, "end": e} for s, e in gfx]},
        ]})

# whole clip 0-30 kept as three 10s pieces, in order
THREE = [{"src_start": 0.0, "src_end": 10.0},
         {"src_start": 10.0, "src_end": 20.0},
         {"src_start": 20.0, "src_end": 30.0}]

def test_total_duration():
    assert rp.total_duration(tl._norm_video(THREE, SRC)) == 30.0

def test_out_to_src_and_back_roundtrip():
    v = tl._norm_video(THREE, SRC)
    assert rp.out_to_src(v, 12.0) == (SRC, 12.0)
    assert rp.src_to_out(v, SRC, 12.0) == 12.0
    assert rp.out_to_src(v, 999.0) is None

def test_reorder_moves_layer_clips_with_their_footage():
    before = _tl(THREE, caps=[(1.0, 2.0, "first"), (21.0, 22.0, "third")])
    reordered = [THREE[2], THREE[0], THREE[1]]          # hook-to-front
    after = rp.ripple(before, reordered)
    caps = tl.track(after, "caption")
    assert {c["text"] for c in caps} == {"first", "third"}
    by = {c["text"]: c for c in caps}
    assert by["third"]["start"] == 1.0       # 21.0 was 1s into the 20-30 piece, now at 0-10
    assert by["first"]["start"] == 11.0      # 1.0 was 1s into 0-10, now the second piece
    assert after["duration"] == 30.0

def test_removing_footage_drops_exactly_its_layer_clips():
    before = _tl(THREE, caps=[(1.0, 2.0, "a"), (12.0, 13.0, "b"), (22.0, 23.0, "c")],
                 gfx=[(12.5, 13.5)])
    after = rp.ripple(before, [THREE[0], THREE[2]])     # middle piece removed
    assert [c["text"] for c in tl.track(after, "caption")] == ["a", "c"]
    assert tl.track(after, "graphic") == []             # the sticker lived in the removed piece
    assert tl.track(after, "caption")[1]["start"] == 12.0   # 22.0 → 2s into the new 2nd piece
    assert after["duration"] == 20.0

def test_identity_when_video_track_unchanged():
    before = _tl(THREE, caps=[(1.0, 2.0, "a"), (25.0, 26.0, "b")])
    after = rp.ripple(before, tl.track(before, "video"))
    assert tl.track(after, "caption") == tl.track(before, "caption")
    assert after["duration"] == before["duration"]

def test_no_clip_lands_outside_the_new_duration():
    before = _tl(THREE, caps=[(s / 2.0, s / 2.0 + 0.9, f"c{s}") for s in range(0, 58)])
    after = rp.ripple(before, [THREE[1]])               # keep only 10-20
    total = after["duration"]
    assert total == 10.0
    for c in tl.track(after, "caption"):
        assert 0.0 <= c["start"] <= total and c["end"] <= total

def test_trimming_a_clip_shortens_and_shifts():
    before = _tl(THREE, caps=[(25.0, 26.0, "late")])
    trimmed = [{"src_start": 0.0, "src_end": 5.0}, THREE[1], THREE[2]]
    after = rp.ripple(before, trimmed)
    assert after["duration"] == 25.0
    assert tl.track(after, "caption")[0]["start"] == 20.0   # 25.0 → 5s into the 20-30 piece
