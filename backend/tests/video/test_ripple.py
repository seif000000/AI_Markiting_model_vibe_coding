# backend/tests/video/test_ripple.py
import copy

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


# --- fix-round-1 regression tests: these all require a NON-contiguous / repeated /
# spanning source layout, which THREE (contiguous 0-10-20-30) cannot exercise. ---

# a non-contiguous track: piece A is src 0-5, piece B is src 20-25 (out 0-5, 5-10)
NONCONTIG = [{"src_start": 0.0, "src_end": 5.0}, {"src_start": 20.0, "src_end": 25.0}]


def test_boundary_caption_survives_on_noncontiguous_cut():
    # C1: a caption starting exactly ON the internal cut (5.0) belongs to piece B
    # (out 5-10), not piece A (out 0-5) — closed-interval tie-break used to hand it
    # to the outgoing piece and lose it entirely when only B survives.
    before = _tl(NONCONTIG, caps=[(5.0, 6.0, "onboundary")])
    after = rp.ripple(before, [NONCONTIG[1]])           # keep only piece B
    caps = tl.track(after, "caption")
    assert [c["text"] for c in caps] == ["onboundary"]
    assert caps[0]["start"] == 0.0
    assert caps[0]["end"] == 1.0                          # length (1.0) preserved


def test_boundary_caption_survives_reorder_too():
    # same caption, track reordered [B, A] instead of trimmed to [B] alone —
    # the brief's second failure mode ("start 10.0, end 10.0 — wrong piece,
    # zero length"); correct is 0.0-1.0, same as the trim case.
    before = _tl(NONCONTIG, caps=[(5.0, 6.0, "onboundary")])
    after = rp.ripple(before, [NONCONTIG[1], NONCONTIG[0]])
    caps = tl.track(after, "caption")
    assert [c["text"] for c in caps] == ["onboundary"]
    assert caps[0]["start"] == 0.0
    assert caps[0]["end"] == 1.0


# the same footage appears twice on the track — a replayed hook
REPEATED = [{"src_start": 0.0, "src_end": 10.0}, {"src_start": 0.0, "src_end": 10.0}]


def test_identity_holds_for_repeated_footage():
    # C2: a source-range search can't tell the two copies of 0-10 apart and always
    # resolves to the first one, so a caption living in the SECOND copy would jump
    # 10s backwards on a completely unedited ripple. Index-identity must prevent it.
    before = _tl(REPEATED, caps=[(5.0, 6.0, "first_copy"), (15.0, 16.0, "second_copy")])
    after = rp.ripple(before, tl.track(before, "video"))
    assert tl.track(after, "caption") == tl.track(before, "caption")


def test_spanning_caption_reorder_preserves_length_not_stretched():
    # I1: a caption 9.5-10.5 spans the cut between piece0 (0-10) and piece1
    # (10-20). Reordered to [T0, T2, T1], piece1 no longer immediately follows
    # piece0, so the caption must be clamped to what's left of piece0 (9.5-10.0),
    # never stretched across the unrelated piece2 that now sits in between
    # (the bug produced 9.5-20.5, an 11-second caption).
    before = _tl(THREE, caps=[(9.5, 10.5, "span")])
    after = rp.ripple(before, [THREE[0], THREE[2], THREE[1]])
    caps = tl.track(after, "caption")
    assert [c["text"] for c in caps] == ["span"]
    assert caps[0]["start"] == 9.5
    assert caps[0]["end"] == 10.0
    assert caps[0]["end"] - caps[0]["start"] <= 1.0          # never longer than the original


def _tl_with_fx(vclips, fx):
    return tl.normalize({
        "duration": 0.0, "base": {"source_video": SRC, "fx": fx},
        "tracks": [{"kind": "video", "clips": list(vclips)}],
    })


def test_base_fx_beats_ripple_survive_and_drop():
    # approved scope addition: base.fx beat times are OUTPUT times too, and must
    # move with a cut like any other layer clip — one beat inside surviving
    # footage (piece0) must move to its new time; one beat inside removed
    # footage (piece1, the middle) must be dropped, not clamped onto whatever's left.
    before = _tl_with_fx(THREE, {"progress_bar": True, "glitch_beats": [5.0, 15.0]})
    after = rp.ripple(before, [THREE[0], THREE[2]])      # middle piece removed
    assert after["base"]["fx"]["glitch_beats"] == [5.0]
    assert after["base"]["fx"]["progress_bar"] is True


def test_ripple_does_not_mutate_input_timeline():
    # non-mutation, including base["fx"] — ripple must never hand back the same
    # nested objects (or edit them in place) even though it deep-remaps them.
    before = _tl_with_fx(THREE, {"progress_bar": True, "glitch_beats": [5.0, 15.0, 25.0]})
    snapshot = copy.deepcopy(before)
    after = rp.ripple(before, [THREE[1], THREE[0], THREE[2]])
    assert before == snapshot
    # m2's actual defect was ALIASING, not mutation — before == snapshot alone
    # would pass even if ripple handed back the SAME fx dict untouched; assert
    # the returned object is a genuinely different one.
    assert after["base"]["fx"] is not before["base"]["fx"]


# --- fix-round-2 regression test: I1's fix only trusted a mapped end ONE piece
# forward, so any clip spanning two-or-more cuts (common once silence-cut pieces
# are 1-3s each) got truncated even on a completely UNCHANGED track. ---

def test_multi_cut_span_survives_unchanged_track():
    # a 20s caption spans all three THREE pieces (two internal cuts); rippling
    # the UNCHANGED track must return it byte-for-byte identical — anything else
    # breaks "unchanged video track ⇒ identity" for every clip longer than one
    # silence-cut piece.
    before = _tl(THREE, caps=[(5.0, 25.0, "long")])
    after = rp.ripple(before, tl.track(before, "video"))
    assert tl.track(after, "caption") == tl.track(before, "caption")
    caps = tl.track(after, "caption")
    assert caps[0]["start"] == 5.0
    assert caps[0]["end"] == 25.0


def test_multi_cut_span_clamps_sensibly_when_reordered():
    # same 5.0-25.0 span, but the track is genuinely reordered (hook-to-front):
    # the chain old_piece0 -> old_piece1 -> old_piece2 no longer survives intact
    # anywhere, so the caption must clamp to what's left of the piece its start
    # landed in — never stretch across unrelated footage.
    before = _tl(THREE, caps=[(5.0, 25.0, "long")])
    after = rp.ripple(before, [THREE[2], THREE[0], THREE[1]])
    caps = tl.track(after, "caption")
    assert [c["text"] for c in caps] == ["long"]
    assert caps[0]["start"] == 15.0
    assert caps[0]["end"] == 20.0
    assert caps[0]["end"] - caps[0]["start"] <= 20.0           # never longer than the original
