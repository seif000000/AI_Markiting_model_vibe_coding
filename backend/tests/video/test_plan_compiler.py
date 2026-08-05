"""Tests for plan_compiler — timing remap (AI Director Task 5)."""
from app.modules.video.plan_compiler import ordered_segments, remap_words

CM = {"duration": 20.0, "language": "ar", "segments": [
    {"id": 0, "start": 0.0, "end": 4.0, "text": "a"},
    {"id": 1, "start": 4.0, "end": 8.0, "text": "b"},
    {"id": 2, "start": 8.0, "end": 12.0, "text": "c"}]}
PLAN = {"keep": [{"segment_id": 1}, {"segment_id": 0}], "hook_segment_id": 1}


def test_ordered_segments_hook_first_with_offsets():
    o = ordered_segments(PLAN, CM)
    assert [s["id"] for s in o] == [1, 0]
    assert o[0]["out_start"] == 0.0 and o[0]["out_end"] == 4.0   # hook seg 1 (4s)
    assert o[1]["out_start"] == 4.0 and o[1]["out_end"] == 8.0   # seg 0 next


def test_remap_words_lands_at_new_times():
    words = [{"word": "hook", "start": 5.0, "end": 5.5},   # in seg1 → out 1.0
             {"word": "drop", "start": 9.0, "end": 9.5},   # in seg2 (not kept) → dropped
             {"word": "intro", "start": 1.0, "end": 1.4}]  # in seg0 → out 4.0+1.0=5.0
    o = ordered_segments(PLAN, CM)
    rw = remap_words(words, o)
    assert [w["word"] for w in rw] == ["hook", "intro"]
    assert abs(rw[0]["start"] - 1.0) < 1e-6
    assert abs(rw[1]["start"] - 5.0) < 1e-6
    assert all(rw[i]["start"] <= rw[i + 1]["start"] for i in range(len(rw) - 1))


def test_total_duration_invariant():
    o = ordered_segments(PLAN, CM)
    total = o[-1]["out_end"]
    assert abs(total - sum(s["src_end"] - s["src_start"] for s in o)) < 1e-6
