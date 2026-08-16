"""End-to-end integration: real ffmpeg cut → compile_plan → timeline (AI Director Task 11).

Generates a tiny clip, feeds a canned Plan (no LLM), runs the REAL cut/concat, and
asserts the output is a valid video whose length ≈ the kept segments and whose timeline
survives timeline.normalize. Mirrors plan_compiler.compile_plan as called from
VideoService.approve_plan (data-only; the real cut now happens lazily via
VideoService._prepare_source at render time — not exercised here, see Task 4).
"""
import os
import subprocess
import uuid

import pytest

from app.modules.video import plan_compiler
from app.modules.video import timeline as tl_lib

FF = os.environ.get("FFMPEG_BINARY") or os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", "..", "ffmpeg.exe"))


def _probe_duration(path):
    exe = FF
    out = subprocess.run(
        [exe, "-hide_banner", "-i", path], capture_output=True, text=True).stderr
    for line in out.splitlines():
        if "Duration:" in line:
            hms = line.split("Duration:")[1].split(",")[0].strip()
            h, m, s = hms.split(":")
            return int(h) * 3600 + int(m) * 60 + float(s)
    return 0.0


@pytest.mark.integration
def test_director_cut_compile_timeline(tmp_path):
    os.environ["FFMPEG_BINARY"] = FF
    if not os.path.exists(FF):
        pytest.skip("ffmpeg binary not found")
    src = str(tmp_path / f"src_{uuid.uuid4().hex[:6]}.mp4")
    subprocess.run([FF, "-hide_banner", "-y", "-f", "lavfi",
                    "-i", "testsrc=s=608x1080:d=12:r=24",
                    "-f", "lavfi", "-i", "sine=frequency=300:duration=12",
                    "-shortest", "-pix_fmt", "yuv420p", src], capture_output=True)
    assert os.path.exists(src)

    # content map: 3 four-second segments; keep seg 2 (hook) + seg 0 → 8s cut
    cm = {"duration": 12.0, "language": "ar", "segments": [
        {"id": 0, "start": 0.0, "end": 4.0, "text": "مقدمة الكلام"},
        {"id": 1, "start": 4.0, "end": 8.0, "text": "الجزء الضعيف"},
        {"id": 2, "start": 8.0, "end": 12.0, "text": "النتيجة القوية"}]}
    plan = {"keep": [{"segment_id": 2}, {"segment_id": 0}], "hook_segment_id": 2,
            "caption_style": "modern_dark", "music_mood": "upbeat",
            "chip_words": ["النتيجة"], "emphasis_words": []}
    words = [{"word": "النتيجة", "start": 9.0, "end": 9.5},
             {"word": "القوية", "start": 9.6, "end": 10.1},
             {"word": "مقدمة", "start": 1.0, "end": 1.5}]

    out = plan_compiler.compile_plan(plan, cm, src, words,
                                     base={"quality": "fast"}, out_dir=str(tmp_path))
    assert "cut_video" not in out   # the cut is data on the video track now, nothing is encoded
    # the video track's src stays the ORIGINAL (real, ffmpeg-probable) source file,
    # sliced hook-first: seg2 (8.0-12.0) then seg0 (0.0-4.0) → 8s total
    vids = tl_lib.track(out["timeline"], "video")
    assert [(v["src"], v["src_start"], v["src_end"]) for v in vids] == \
        [(src, 8.0, 12.0), (src, 0.0, 4.0)]
    assert out["timeline"]["duration"] == 8.0
    # sanity: the ORIGINAL file really does contain those slices (real ffmpeg probe)
    src_dur = _probe_duration(src)
    assert src_dur >= 12.0 - 0.5
    # hook-first remap: النتيجة (seg2 → out ~1.0s) comes before مقدمة (seg0 → out ~5.0s)
    assert [w["word"] for w in out["words"][:3]] == ["النتيجة", "القوية", "مقدمة"]
    # the compiled timeline survives normalization without losing the ORIGINAL source
    norm = tl_lib.normalize(out["timeline"])
    assert (norm.get("base") or {}).get("source_video") == src
    chips = [g for t in norm["tracks"] if t["kind"] == "graphic" for g in t["clips"]]
    assert any(g.get("text") == "النتيجة" for g in chips)
