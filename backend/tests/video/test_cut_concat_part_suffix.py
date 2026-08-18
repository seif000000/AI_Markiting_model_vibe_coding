"""The concat muxer must be named explicitly, because the caller writes to a `.part` file.

`VideoService._prepare_source` writes the cut to `cut_<key>.mp4.part` and only `os.replace`s
it into place once ffmpeg succeeds (an atomic write, so a killed render can never leave a
half-written cut in the cache). ffmpeg picks its output format from the file EXTENSION, and
`.part` is not a format — so the concat died with

    Error initializing the muxer for ...cut_<key>.mp4.part: Invalid argument

which failed EVERY timeline render whose video track had more than one clip: every reel, and
every full montage with silence gaps cut out. Proven 2026-08-18 by running the identical
command twice, changing only the output name (`.mp4` -> rc=0, `.mp4.part` -> muxer error).

Fix: pass `-f mp4` so the muxer never depends on the caller's filename.
"""
import subprocess

import app.modules.video.plan_compiler as pc


def _fake_run_factory(seen):
    def _fake_run(cmd, **kwargs):
        seen.append(cmd)
        class _Result:
            returncode = 0
            stderr = ""
        return _Result()
    return _fake_run


def _concat_cmd(seen):
    return next(c for c in seen if "concat" in c)


def test_concat_names_the_muxer_explicitly(monkeypatch, tmp_path):
    monkeypatch.setattr(pc, "_bind_ffmpeg", lambda: None)
    monkeypatch.setattr(pc, "_pick_encoder", lambda q: ("libx264", []))
    seen = []
    monkeypatch.setattr(subprocess, "run", _fake_run_factory(seen))

    # the real caller's shape: an atomic-write temp name ffmpeg cannot infer a format from
    out_path = str(tmp_path / "cut_deadbeef.mp4.part")
    ordered = [{"id": 0, "src_start": 0.0, "src_end": 1.0},
               {"id": 1, "src_start": 2.0, "src_end": 3.0}]
    pc._ffmpeg_cut_concat(ordered, "src.mp4", out_path)

    cmd = _concat_cmd(seen)
    out_i = cmd.index(out_path)
    fmt_flags = [i for i, a in enumerate(cmd) if a == "-f" and i < out_i]
    # the LAST -f before the output names the OUTPUT muxer (the first one is the concat demuxer)
    assert len(fmt_flags) >= 2, "output muxer not named — ffmpeg will guess from the '.part' suffix"
    assert cmd[fmt_flags[-1] + 1] == "mp4"
