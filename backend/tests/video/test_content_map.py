"""Tests for content_map — segmentation + enrichment (AI Director Task 1 & 2)."""
from app.modules.video.content_map import segment_words, build_content_map


def _w(word, s, e):
    return {"word": word, "start": s, "end": e}


# ── Task 1: segment_words ───────────────────────────────────────────────
def test_splits_on_long_pause():
    words = [_w("ازيك", 0.0, 0.4), _w("عامل", 0.5, 0.9),
             _w("ايه", 3.0, 3.4), _w("النهاردة", 3.5, 3.9)]  # 2.1s gap before "ايه"
    segs = segment_words(words, min_pause=0.6)
    assert len(segs) == 2
    assert segs[0]["text"] == "ازيك عامل"
    assert segs[1]["start"] == 3.0 and segs[1]["end"] == 3.9
    assert segs[0]["word_idxs"] == [0, 1] and segs[1]["word_idxs"] == [2, 3]


def test_caps_segment_count():
    words = [_w(str(i), i * 2.0, i * 2.0 + 0.3) for i in range(200)]  # all far apart
    segs = segment_words(words, max_segments=120)
    assert len(segs) <= 120


def test_empty_input():
    assert segment_words([]) == []


# ── Task 2: build_content_map ───────────────────────────────────────────
def test_build_content_map_enriches():
    words = [_w("ازيك", 0.0, 0.4), _w("عامل.", 0.5, 0.9),
             _w("ايه", 3.0, 3.4), _w("ياعم", 3.5, 3.9)]
    cm = build_content_map(
        words, duration=4.2, language="ar",
        scenes=[2.0], highlights=[{"t": 3.2, "score": 8.0}, {"t": 0.2, "score": 2.0}],
        emotions=[{"t": 3.6, "emotion": "happiness"}], beats=[0.5])
    assert cm["duration"] == 4.2 and cm["language"] == "ar"
    s0, s1 = cm["segments"]
    assert s0["id"] == 0 and s1["id"] == 1
    assert s0["scene_id"] == 0 and s1["scene_id"] == 1        # cut at 2.0
    assert s1["salience"] == 1.0 and s0["salience"] < s1["salience"]  # 8.0 is the max
    assert s1["emotion"] == "happiness" and s0["emotion"] == "neutral"
    assert s0["on_beat"] is True and s1["on_beat"] is False
