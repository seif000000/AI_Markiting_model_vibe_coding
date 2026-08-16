from app.modules.video import reels


def _u(n_segments=20, seg=10.0, chapters=None, salience=None):
    segs = [{"id": i, "start": i * seg, "end": (i + 1) * seg, "text": f"s{i}",
             "salience": (salience or {}).get(i, 0.1), "emotion": "neutral"}
            for i in range(n_segments)]
    return {"duration": n_segments * seg, "language": "ar",
            "speech": {"words": [], "segments": segs},
            "audio": {"emphasis_beats": [], "silences": []},
            "visual": {"scenes": [], "person_present": True, "emotions": [], "frames": []},
            "story": {"chapters": chapters or [], "hook_candidates": [], "ctas": []},
            "layers_ok": {"speech": True, "audio": True, "visual": True,
                          "frames": False, "story": bool(chapters)}}


def test_max_reels_by_duration():
    assert reels.max_reels_for(45.0) == 0
    assert reels.max_reels_for(120.0) == 2
    assert reels.max_reels_for(400.0) == 4


def test_windows_come_from_chapters_when_available():
    u = _u(chapters=[{"start": 0.0, "end": 40.0, "title": "أ"},
                     {"start": 40.0, "end": 90.0, "title": "ب"}])
    w = reels.candidate_windows(u)
    assert [x["source"] for x in w] == ["chapter", "chapter"]
    assert w[0]["end"] - w[0]["start"] <= 60.0
    assert all(x["segment_ids"] for x in w)


def test_windows_fall_back_to_salience_peaks():
    u = _u(salience={7: 0.95, 15: 0.8})
    w = reels.candidate_windows(u)
    assert w and all(x["source"] == "highlight" for x in w)
    assert w[0]["score"] >= w[-1]["score"]                       # ranked
    assert any(7 in x["segment_ids"] for x in w)


def test_windows_never_overlap_and_respect_length_bounds():
    u = _u(n_segments=40, salience={i: 0.9 - i * 0.01 for i in range(40)})
    w = sorted(reels.candidate_windows(u), key=lambda x: x["start"])
    for a, b in zip(w, w[1:]):
        assert a["end"] <= b["start"]
    for x in w:
        assert 15.0 <= x["end"] - x["start"] <= 60.0


def test_no_segments_returns_no_windows():
    assert reels.candidate_windows(_u(n_segments=0)) == []


def test_chapter_boundary_containment_no_segment_id_in_two_windows():
    # Real speech doesn't stop conveniently at chapter cuts: segment 4 (38-46)
    # straddles the boundary between the two chapters (0-42 / 42-90). It must be
    # attributed to AT MOST one window — not overlap-tested into both — and every
    # returned window's [start, end] must match its own first/last kept segment.
    segs = [
        {"id": 0, "start": 0.0, "end": 10.0, "text": "s0", "salience": 0.1},
        {"id": 1, "start": 10.0, "end": 20.0, "text": "s1", "salience": 0.1},
        {"id": 2, "start": 20.0, "end": 30.0, "text": "s2", "salience": 0.1},
        {"id": 3, "start": 30.0, "end": 38.0, "text": "s3", "salience": 0.1},
        {"id": 4, "start": 38.0, "end": 46.0, "text": "s4", "salience": 0.1},
        {"id": 5, "start": 46.0, "end": 56.0, "text": "s5", "salience": 0.1},
        {"id": 6, "start": 56.0, "end": 66.0, "text": "s6", "salience": 0.1},
        {"id": 7, "start": 66.0, "end": 76.0, "text": "s7", "salience": 0.1},
        {"id": 8, "start": 76.0, "end": 86.0, "text": "s8", "salience": 0.1},
        {"id": 9, "start": 86.0, "end": 90.0, "text": "s9", "salience": 0.1},
    ]
    u = {"duration": 90.0, "language": "ar",
         "speech": {"words": [], "segments": segs},
         "audio": {"emphasis_beats": [], "silences": []},
         "visual": {"scenes": [], "person_present": True, "emotions": [], "frames": []},
         "story": {"chapters": [{"start": 0.0, "end": 42.0, "title": "أ"},
                                 {"start": 42.0, "end": 90.0, "title": "ب"}],
                    "hook_candidates": [], "ctas": []},
         "layers_ok": {"speech": True, "audio": True, "visual": True,
                       "frames": False, "story": True}}
    w = reels.candidate_windows(u)
    assert w
    seen_ids = []
    for win in w:
        seen_ids.extend(win["segment_ids"])
        kept = [s for s in segs if s["id"] in win["segment_ids"]]
        assert kept
        assert win["start"] == min(s["start"] for s in kept)
        assert win["end"] == max(s["end"] for s in kept)
    assert len(seen_ids) == len(set(seen_ids)), "no segment id should appear in more than one window"
