"""plan_compiler._ffmpeg_cut_concat must bind ffmpeg and pick its encoder the SAME way
every other ffmpeg caller in this codebase does (composer._bind_ffmpeg / _pick_encoder),
not hardcode h264_nvenc — a host with no NVIDIA GPU (or ffmpeg only via imageio-ffmpeg)
must still be able to cut (Task 4, fix round 1, finding I3b)."""
import os
import subprocess

import app.modules.video.plan_compiler as pc


def _fake_run_factory(seen):
    def _fake_run(cmd, **kwargs):
        seen.append(cmd)
        class _Result:
            returncode = 0
        return _Result()
    return _fake_run


def test_cut_concat_binds_ffmpeg_and_uses_the_shared_encoder_picker(monkeypatch, tmp_path):
    bind_calls = []
    monkeypatch.setattr(pc, "_bind_ffmpeg", lambda: bind_calls.append(1))
    monkeypatch.setattr(pc, "_pick_encoder", lambda quality: ("libx264", ["-preset", "slow", "-crf", "18"]))
    seen = []
    monkeypatch.setattr(subprocess, "run", _fake_run_factory(seen))

    out_path = str(tmp_path / "out.mp4")
    ordered = [{"id": 0, "src_start": 0.0, "src_end": 1.0},
               {"id": 1, "src_start": 2.0, "src_end": 3.0}]
    result = pc._ffmpeg_cut_concat(ordered, "src.mp4", out_path)

    assert result == out_path
    assert bind_calls == [1]                       # _bind_ffmpeg() ran before any cut
    cut_cmds = seen[:2]                             # one ffmpeg call per kept segment
    for cmd in cut_cmds:
        assert "-c:v" in cmd
        assert cmd[cmd.index("-c:v") + 1] == "libx264"
        assert "h264_nvenc" not in cmd              # never hardcoded any more


def test_cut_concat_uses_nvenc_when_the_shared_picker_reports_it(monkeypatch, tmp_path):
    monkeypatch.setattr(pc, "_bind_ffmpeg", lambda: None)
    monkeypatch.setattr(pc, "_pick_encoder", lambda quality: ("h264_nvenc", ["-preset", "p7", "-cq", "19"]))
    seen = []
    monkeypatch.setattr(subprocess, "run", _fake_run_factory(seen))

    out_path = str(tmp_path / "out.mp4")
    pc._ffmpeg_cut_concat([{"id": 0, "src_start": 0.0, "src_end": 1.0}], "src.mp4", out_path)

    cmd = seen[0]
    assert cmd[cmd.index("-c:v") + 1] == "h264_nvenc"


def test_temp_parts_and_listfile_are_cleaned_up_on_success(monkeypatch, tmp_path):
    monkeypatch.setattr(pc, "_bind_ffmpeg", lambda: None)
    monkeypatch.setattr(pc, "_pick_encoder", lambda quality: ("libx264", ["-preset", "slow", "-crf", "18"]))
    monkeypatch.setattr(subprocess, "run", _fake_run_factory([]))

    out_path = str(tmp_path / "out.mp4")
    pc._ffmpeg_cut_concat([{"id": 0, "src_start": 0.0, "src_end": 1.0}], "src.mp4", out_path)

    leftovers = [f for f in os.listdir(str(tmp_path))
                 if f.startswith("_part_") or f.startswith("_cut_")]
    assert leftovers == []
