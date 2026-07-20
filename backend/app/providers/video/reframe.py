"""Auto-reframe (landscape → vertical 9:16) with face tracking + smart effects.

Two "make it look like a real editor cut it" features live here, and both are
designed to run *inside the single caption-burn ffmpeg pass* — no extra encode:

  1) FACE-TRACKED REFRAME. A landscape/16:9 talking-head clip is cropped to a
     vertical 9:16 window that PANS to keep the speaker's face in frame (like
     Opus/CapCut auto-reframe). Faces are found with YuNet — a 230 KB ONNX model
     that runs fast on the CPU — sampled a few times per second, then the pan is
     heavily smoothed (EMA) so it glides instead of jittering. The pan is emitted
     as an ffmpeg `sendcmd` script that drives the `crop` filter's x/y over time.

  2) SMART EFFECTS. Instead of a blanket zoom, we read the audio envelope, find
     the loud/emphasis moments, and emit a `zoompan` z-expression that punches in
     ~8% right on those beats and eases back out. Punchy where the speaker is
     hitting a point; still everywhere else.

Everything is BEST-EFFORT. Missing model, no face, unreadable audio → we fall
back to a centred crop / no pulse, so a render never fails because of reframing.
The model path defaults to the copy bundled inside the repo (models/face/…) so
the whole feature is portable; override with FACE_MODEL_FILE.
"""
from __future__ import annotations

import os
import subprocess
from typing import List, Optional, Tuple

from app.core.logging import get_logger

logger = get_logger(__name__)

# ---- tunables (env-overridable) --------------------------------------------
_DETECT_FPS = float(os.getenv("REFRAME_DETECT_FPS", "5"))     # face samples / sec
_CMD_FPS = float(os.getenv("REFRAME_CMD_FPS", "12"))          # crop keyframes / sec
_SMOOTH = float(os.getenv("REFRAME_SMOOTH", "0.82"))          # EMA weight (0..1) — higher = calmer
_MAX_SAMPLES = int(os.getenv("REFRAME_MAX_SAMPLES", "600"))   # hard cap on detections
_PULSE_GAIN = float(os.getenv("EFFECT_ZOOM_GAIN", "0.08"))    # punch-in depth (8%)
_PULSE_WIDTH = float(os.getenv("EFFECT_ZOOM_WIDTH", "0.16"))  # pulse half-width (s)
_MAX_PULSES = int(os.getenv("EFFECT_MAX_PULSES", "10"))       # cap emphasis beats
_MIN_PULSE_GAP = float(os.getenv("EFFECT_MIN_GAP", "1.1"))    # min sec between beats


def model_path() -> Optional[str]:
    """Absolute path to the bundled YuNet ONNX model, or None if not present."""
    override = os.getenv("FACE_MODEL_FILE")
    if override and os.path.exists(override):
        return override
    here = os.path.dirname(os.path.abspath(__file__))
    root = os.path.abspath(os.path.join(here, "..", "..", ".."))  # backend/
    cand = os.path.join(root, "models", "face", "face_detection_yunet_2023mar.onnx")
    return cand if os.path.exists(cand) else None


# rotate code (degrees clockwise) -> (cv2 rotate flag or None, ffmpeg transpose chain)
_ROT_FFMPEG = {0: "", 90: "transpose=1", 180: "transpose=1,transpose=1", 270: "transpose=2"}


def _cv_rotate(frame, deg: int):
    import cv2
    if deg == 90:
        return cv2.rotate(frame, cv2.ROTATE_90_CLOCKWISE)
    if deg == 180:
        return cv2.rotate(frame, cv2.ROTATE_180)
    if deg == 270:
        return cv2.rotate(frame, cv2.ROTATE_90_COUNTERCLOCKWISE)
    return frame


def _face_score(detector, frame) -> float:
    """Best face's (area * confidence) in `frame`, 0 if none. YuNet is trained on
    UPRIGHT faces, so the rotation that yields the highest score is the one that
    stands the video the right way up."""
    h, w = frame.shape[:2]
    detector.setInputSize((w, h))
    try:
        _, faces = detector.detect(frame)
    except Exception:  # noqa: BLE001
        return 0.0
    if faces is None or not len(faces):
        return 0.0
    best = 0.0
    for f in faces:
        conf = float(f[14]) if len(f) > 14 else 1.0
        best = max(best, float(f[2]) * float(f[3]) * max(0.1, conf))
    return best


def detect_orientation(video_path: str) -> int:
    """Degrees CLOCKWISE the footage must be rotated to stand upright (0/90/180/270).

    Phone clips shot in portrait but stored landscape (rotation flag stripped on
    upload) otherwise render sideways. We sample a few frames, score faces at all
    four rotations, and pick the winner — but only override 0° when it's a clear
    win, so correctly-oriented video is never needlessly rotated. Best-effort: any
    problem returns 0 (no rotation)."""
    mp = model_path()
    if not mp:
        return 0
    try:
        import cv2
    except Exception:  # noqa: BLE001
        return 0
    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        return 0
    try:
        n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT)) or 0
        detector = cv2.FaceDetectorYN.create(mp, "", (320, 320), score_threshold=0.5)
        picks = [int(n * f) for f in (0.15, 0.35, 0.5, 0.65, 0.85)] if n else [0, 15, 30]
        totals = {0: 0.0, 90: 0.0, 180: 0.0, 270: 0.0}
        seen = 0
        for idx in picks:
            cap.set(cv2.CAP_PROP_POS_FRAMES, idx)
            ok, frame = cap.read()
            if not ok or frame is None:
                continue
            seen += 1
            for deg in (0, 90, 180, 270):
                totals[deg] += _face_score(detector, _cv_rotate(frame, deg))
        if not seen:
            return 0
        best = max(totals, key=totals.get)
        if best != 0 and totals[best] > 1.4 * max(totals[0], 1e-6):
            logger.info("reframe: auto-orientation → rotate %d° (scores %s)",
                        best, {k: round(v) for k, v in totals.items()})
            return best
        return 0
    finally:
        cap.release()


# ---------------------------------------------------------------------------
# 1) Face tracking
# ---------------------------------------------------------------------------
def track_faces(video_path: str, rotate: int = 0) -> Optional[Tuple[int, int, float, List[Tuple[float, float, float]]]]:
    """Sample the clip and locate the dominant face over time.

    Returns (width, height, duration, samples) where samples is a list of
    (t, cx, cy) face-centre pixels (only for frames where a face was found), or
    None if OpenCV/the model is unavailable. The caller decides how to smooth
    and what to do when samples are sparse.
    """
    mp = model_path()
    if not mp:
        logger.info("reframe: no face model found (models/face/…onnx) — skipping tracking")
        return None
    try:
        import cv2  # lazy: only the reframe path needs OpenCV
    except Exception as exc:  # noqa: BLE001
        logger.info("reframe: OpenCV not installed (%s) — skipping tracking", exc)
        return None

    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        logger.warning("reframe: could not open %s", video_path)
        return None
    try:
        rw = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)) or 0
        rh = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)) or 0
        fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
        n_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT)) or 0
        if not (rw and rh):
            return None
        duration = (n_frames / fps) if (n_frames and fps) else 0.0
        # After rotation the frame dimensions swap for 90°/270°.
        w, h = (rh, rw) if rotate in (90, 270) else (rw, rh)

        detector = cv2.FaceDetectorYN.create(mp, "", (w, h), score_threshold=0.6)
        detector.setInputSize((w, h))

        step = max(1, int(round(fps / max(0.5, _DETECT_FPS))))
        # cap total detections so a long clip can't blow the time budget
        if n_frames and n_frames // step > _MAX_SAMPLES:
            step = max(step, n_frames // _MAX_SAMPLES)

        samples: List[Tuple[float, float, float]] = []
        idx = 0
        while True:
            cap.set(cv2.CAP_PROP_POS_FRAMES, idx)
            ok, frame = cap.read()
            if not ok or frame is None:
                break
            if rotate:
                frame = _cv_rotate(frame, rotate)
            t = idx / fps if fps else idx / 30.0
            try:
                _, faces = detector.detect(frame)
            except Exception:  # noqa: BLE001 — a bad frame shouldn't kill tracking
                faces = None
            if faces is not None and len(faces):
                # pick the strongest face: largest box weighted by confidence
                best, best_score = None, -1.0
                for f in faces:
                    fx, fy, fw, fh = float(f[0]), float(f[1]), float(f[2]), float(f[3])
                    conf = float(f[14]) if len(f) > 14 else 1.0
                    score = fw * fh * max(0.1, conf)
                    if score > best_score:
                        best_score, best = score, (fx + fw / 2.0, fy + fh / 2.0)
                if best:
                    samples.append((t, best[0], best[1]))
            idx += step
            if n_frames and idx >= n_frames:
                break
            if len(samples) >= _MAX_SAMPLES:
                break
        if not duration and samples:
            duration = samples[-1][0] + 1.0
        logger.info("reframe: %d face sample(s) over %.1fs (%dx%d)", len(samples), duration, w, h)
        return w, h, duration, samples
    finally:
        cap.release()


def _crop_size(src_w: int, src_h: int, out_w: int, out_h: int) -> Tuple[int, int]:
    """Largest crop of the OUTPUT aspect ratio that fits inside the source."""
    ar = out_w / out_h
    cw, ch = int(round(src_h * ar)), src_h
    if cw > src_w:
        cw, ch = src_w, int(round(src_w / ar))
    cw = min(src_w, max(2, cw - (cw % 2)))
    ch = min(src_h, max(2, ch - (ch % 2)))
    return cw, ch


def _smoothed_track(
    samples: List[Tuple[float, float, float]], duration: float,
    src_w: int, src_h: int, cw: int, ch: int,
) -> List[Tuple[float, float, float]]:
    """Turn sparse face samples into dense, EMA-smoothed (t, x, y) crop TOP-LEFT
    keyframes clamped inside the frame. Missing stretches hold the last centre
    (falling back to the frame centre when we never saw a face)."""
    cx_default, cy_default = src_w / 2.0, src_h / 2.0
    n = max(2, int(round(max(duration, 0.1) * _CMD_FPS)))
    dt = duration / (n - 1) if n > 1 else duration

    keys: List[Tuple[float, float, float]] = []
    si = 0
    ema_x, ema_y = (samples[0][1] if samples else cx_default), (samples[0][2] if samples else cy_default)
    for i in range(n):
        t = i * dt
        # nearest-preceding sample (samples are time-ordered)
        while si + 1 < len(samples) and samples[si + 1][0] <= t:
            si += 1
        if samples:
            tgt_x, tgt_y = samples[si][1], samples[si][2]
        else:
            tgt_x, tgt_y = cx_default, cy_default
        ema_x = _SMOOTH * ema_x + (1 - _SMOOTH) * tgt_x
        ema_y = _SMOOTH * ema_y + (1 - _SMOOTH) * tgt_y
        x = min(max(0.0, ema_x - cw / 2.0), max(0.0, src_w - cw))
        y = min(max(0.0, ema_y - ch / 2.0), max(0.0, src_h - ch))
        keys.append((t, x, y))
    return keys


def build_pan_sendcmd(
    src_w: int, src_h: int, out_w: int, out_h: int,
    duration: float, samples: List[Tuple[float, float, float]],
) -> Optional[Tuple[int, int, str]]:
    """Plan the pan. Returns (crop_w, crop_h, sendcmd_text) or None if a static
    centre crop is enough (source already ~target aspect, or no motion needed)."""
    cw, ch = _crop_size(src_w, src_h, out_w, out_h)
    slack_x, slack_y = src_w - cw, src_h - ch
    if slack_x < 4 and slack_y < 4:
        return None  # nothing to pan — source already matches the target frame
    keys = _smoothed_track(samples, duration, src_w, src_h, cw, ch)
    lines = []
    for t, x, y in keys:
        parts = []
        if slack_x >= 4:
            parts.append(f"crop x {x:.1f}")
        if slack_y >= 4:
            parts.append(f"crop y {y:.1f}")
        if parts:
            lines.append(f"{t:.3f} {', '.join(parts)};")
    if not lines:
        return None
    return cw, ch, "\n".join(lines)


# ---------------------------------------------------------------------------
# 2) Smart effects — emphasis-driven zoom pulses
# ---------------------------------------------------------------------------
def _load_audio_envelope(audio_path: str, hop_s: float = 0.05) -> Optional[Tuple[List[float], float]]:
    """Decode audio → short-time RMS envelope. Returns (rms_per_hop, hop_s) or None.

    Uses the bundled ffmpeg to stream mono 8 kHz s16le, so no audio library is
    needed and it works on the same portable binary the rest of the pipeline uses.
    """
    try:
        import numpy as np
    except Exception:  # noqa: BLE001
        return None
    exe = os.environ.get("FFMPEG_BINARY", "ffmpeg")
    sr = 8000
    try:
        proc = subprocess.run(
            [exe, "-hide_banner", "-nostats", "-i", audio_path,
             "-ac", "1", "-ar", str(sr), "-f", "s16le", "-"],
            capture_output=True, timeout=90,
        )
    except Exception as exc:  # noqa: BLE001
        logger.info("effects: audio decode failed (%s)", exc)
        return None
    if proc.returncode != 0 or not proc.stdout:
        return None
    pcm = np.frombuffer(proc.stdout, dtype=np.int16).astype(np.float32) / 32768.0
    if pcm.size == 0:
        return None
    hop = max(1, int(sr * hop_s))
    n = pcm.size // hop
    if n < 4:
        return None
    frames = pcm[: n * hop].reshape(n, hop)
    rms = np.sqrt((frames ** 2).mean(axis=1) + 1e-9)
    return rms.tolist(), hop_s


def find_emphasis_beats(audio_path: str, duration: float) -> List[float]:
    """Timestamps (s) of the loud/emphasis moments to punch in on. Empty on any
    problem — the caller then simply renders without pulses."""
    env = _load_audio_envelope(audio_path)
    if not env:
        return []
    try:
        import numpy as np
    except Exception:  # noqa: BLE001
        return []
    rms, hop_s = env
    a = np.asarray(rms, dtype=np.float32)
    if a.size < 5:
        return []
    # smooth a touch so we catch syllable-level peaks, not sample noise
    k = np.ones(3, dtype=np.float32) / 3.0
    sm = np.convolve(a, k, mode="same")
    thr = float(sm.mean() + 1.0 * sm.std())
    min_gap_frames = int(_MIN_PULSE_GAP / hop_s)

    beats: List[Tuple[float, float]] = []  # (time, strength)
    last = -10 ** 9
    for i in range(1, len(sm) - 1):
        if sm[i] >= thr and sm[i] >= sm[i - 1] and sm[i] >= sm[i + 1]:
            if i - last >= min_gap_frames:
                beats.append((i * hop_s, float(sm[i])))
                last = i
    # keep the strongest few, back in chronological order
    beats.sort(key=lambda b: b[1], reverse=True)
    # Scale the number of punch-ins with length: a fixed 10 beats over 4 min is one
    # every 24s (flat). ~1 beat / 9s keeps a long clip dynamic, capped so it never buzzes.
    cap = min(40, max(_MAX_PULSES, int(round(duration / 9.0))))
    beats = beats[:cap]
    times = sorted(t for t, _ in beats if 0.2 < t < max(0.3, duration - 0.1))
    logger.info("effects: %d emphasis beat(s)", len(times))
    return times


def zoom_expr(beats: List[float], out_fps: float, *, base_ramp: bool = False, duration: float = 0.0, base_zoom: float = 1.0) -> Optional[str]:
    """Build a zoompan `z` expression: `base_zoom` baseline (a constant punch-in that
    fills the frame with the speaker) + a smooth gaussian punch-in at each emphasis
    beat. `base_ramp` adds the slow full-clip Ken-Burns push on top. Uses `on` (output
    frame index) → time, so it's self-contained in ffmpeg."""
    terms = [f"{base_zoom:.3f}"]
    if base_ramp and duration > 0:
        total = max(1, int(round(duration * out_fps)))
        terms.append(f"{_slow_gain(base_ramp)}*min(on/{total},1)")
    inv2w2 = 1.0 / (2.0 * _PULSE_WIDTH * _PULSE_WIDTH)
    for t in beats:
        # gaussian pulse centred at beat time t: gain*exp(-((tt-t)^2)/(2w^2))
        terms.append(f"{_PULSE_GAIN:.3f}*exp(-pow(on/{out_fps:.3f}-{t:.3f}\\,2)*{inv2w2:.3f})")
    # Nothing to render only when there's no base zoom, no ramp and no beats.
    if len(terms) == 1 and base_zoom <= 1.0001:
        return None
    cap = max(1.12, base_zoom + 0.16)
    return "min(" + "+".join(terms) + f"\\,{cap:.3f})"


def _slow_gain(_flag) -> float:
    return 0.06
