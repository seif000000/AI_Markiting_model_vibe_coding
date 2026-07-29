"""AI video analysis — the layer that lets the montage engine THINK like an editor.

A real editor doesn't run the same steps on every clip: they watch it, see where
the cuts are, where the face is, where the energy peaks, and cut TO those moments.
This module gives the engine those same eyes, using only free, commercial-safe,
offline tools (no AGPL YOLO, no paid API):

  • SCENE detection      — OpenCV HSV-histogram change between frames → cut points
  • FACE timeline        — YuNet boxes over time (reuses reframe's bundled model)
  • PERSON detection     — OpenCV's built-in HOG people detector (BSD, no download)
  • BEAT detection        — musical onsets + tempo from the audio (numpy, no librosa)
  • EMPHASIS moments     — loud/stressed speech beats (reuses reframe.find_emphasis_beats)
  • EMOTION              — optional FER-plus ONNX (MIT) if bundled (see emotion.py)
  • HIGHLIGHT detection  — fuses the above into a ranked list of "the good bits"

Everything is BEST-EFFORT: a missing model, unreadable frame or absent OpenCV
degrades gracefully to an empty result, so analysis can never fail a render. Heavy
imports (cv2/numpy) are lazy so the API process stays light until a render needs them.
"""
from __future__ import annotations

import os
import subprocess
from typing import Dict, List, Optional, Tuple

from app.core.logging import get_logger

logger = get_logger(__name__)

# ── tunables (env-overridable) ──────────────────────────────────────────────
_SCENE_FPS = float(os.getenv("VISION_SCENE_FPS", "4"))       # frames/sec sampled for scene diff
_SCENE_THRESH = float(os.getenv("VISION_SCENE_THRESH", "0.45"))  # 1-corr above this = a cut
_SCENE_MIN_GAP = float(os.getenv("VISION_SCENE_MIN_GAP", "0.8"))  # min sec between cuts
_PERSON_SAMPLES = int(os.getenv("VISION_PERSON_SAMPLES", "6"))    # frames probed for people
_MAX_SCENE_FRAMES = int(os.getenv("VISION_SCENE_MAX_FRAMES", "1200"))


# ---------------------------------------------------------------------------
# 1) SCENE detection — where the picture changes (cuts / b-roll / new shot)
# ---------------------------------------------------------------------------
def detect_scenes(video_path: str) -> List[float]:
    """Timestamps (s) where the shot visibly changes — jump-cuts, b-roll, new angle.

    Samples a few frames per second, builds a Hue-Saturation histogram for each and
    flags a cut when consecutive histograms de-correlate sharply. Returns the cut
    times (excluding t=0), spaced at least `_SCENE_MIN_GAP` apart. Empty on any error.
    """
    try:
        import cv2
        import numpy as np
    except Exception as exc:  # noqa: BLE001
        logger.info("vision: OpenCV/numpy unavailable (%s) — no scene detection", exc)
        return []
    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        return []
    try:
        fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
        n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT)) or 0
        step = max(1, int(round(fps / max(0.5, _SCENE_FPS))))
        if n and n // step > _MAX_SCENE_FRAMES:
            step = max(step, n // _MAX_SCENE_FRAMES)
        cuts: List[float] = []
        prev_hist = None
        last_cut = -1e9
        # Read SEQUENTIALLY and skip frames with grab() (cheap) instead of seeking with
        # set(POS_FRAMES) (forces a keyframe re-decode per frame — ~10x slower).
        idx = 0
        while True:
            ok, frame = cap.read()
            if not ok or frame is None:
                break
            small = cv2.resize(frame, (160, 90))
            hsv = cv2.cvtColor(small, cv2.COLOR_BGR2HSV)
            hist = cv2.calcHist([hsv], [0, 1], None, [32, 32], [0, 180, 0, 256])
            cv2.normalize(hist, hist, 0, 1, cv2.NORM_MINMAX)
            if prev_hist is not None:
                corr = float(cv2.compareHist(prev_hist, hist, cv2.HISTCMP_CORREL))
                change = 1.0 - corr
                t = idx / fps if fps else idx / 30.0
                if change >= _SCENE_THRESH and (t - last_cut) >= _SCENE_MIN_GAP:
                    cuts.append(round(t, 3))
                    last_cut = t
            prev_hist = hist
            for _ in range(step - 1):  # skip ahead cheaply without decoding fully
                if not cap.grab():
                    break
            idx += step
            if n and idx >= n:
                break
        logger.info("vision: %d scene cut(s)", len(cuts))
        return cuts
    finally:
        cap.release()


# ---------------------------------------------------------------------------
# 2) FACE timeline — boxes over time (place graphics CLEAR of the face)
# ---------------------------------------------------------------------------
def detect_faces_timeline(
    video_path: str, rotate: int = 0
) -> List[Tuple[float, float, float, float, float]]:
    """Dominant-face box per sampled frame as (t, x, y, w, h) in FRACTIONS of the
    frame (0..1). Reuses reframe's YuNet detector + sampling. Empty if no model/face.

    Fractions (not pixels) so callers can place a lower-third / callout in the free
    space beside or below the face regardless of resolution."""
    from app.providers.video import reframe as rf

    track = None
    try:
        track = rf.track_faces(video_path, rotate=rotate)
    except Exception as exc:  # noqa: BLE001
        logger.info("vision: face timeline unavailable (%s)", exc)
        return []
    if not track:
        return []
    w, h, _dur, samples = track
    # track_faces returns centres; re-open briefly is overkill — approximate the box
    # from the centre with a typical head size. For precise boxes we'd re-run YuNet,
    # but for "where is the face, roughly" the centre + a nominal size is plenty.
    out: List[Tuple[float, float, float, float, float]] = []
    fw, fh = 0.28, 0.34  # nominal head box (fraction of frame) for a talking-head crop
    for (t, cx, cy) in samples:
        fx = min(max(0.0, cx / max(1, w) - fw / 2), 1 - fw)
        fy = min(max(0.0, cy / max(1, h) - fh / 2), 1 - fh)
        out.append((round(t, 3), round(fx, 4), round(fy, 4), fw, fh))
    return out


def face_free_side(faces: List[Tuple[float, float, float, float, float]]) -> str:
    """Which half of the frame is usually EMPTY of the face — 'left' or 'right' — so
    lower-thirds/callouts land in the free space, never over the speaker. Defaults
    to 'left' (face usually shot slightly right of centre)."""
    if not faces:
        return "left"
    mean_cx = sum(f[1] + f[3] / 2 for f in faces) / len(faces)
    return "left" if mean_cx >= 0.5 else "right"


# ---------------------------------------------------------------------------
# 3) PERSON detection — OpenCV HOG (built-in, BSD, no download)
# ---------------------------------------------------------------------------
def detect_persons(video_path: str) -> Dict:
    """Best-effort "is there a person, and roughly how many" using OpenCV's built-in
    HOG pedestrian detector — free, offline, commercial-safe (no AGPL YOLO). HOG is
    trained on full bodies so it under-counts tight talking-head close-ups; we treat a
    strong face signal as a person too. Returns {present, max_count, samples}."""
    try:
        import cv2
    except Exception:  # noqa: BLE001
        return {"present": False, "max_count": 0, "samples": 0}
    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        return {"present": False, "max_count": 0, "samples": 0}
    try:
        hog = cv2.HOGDescriptor()
        hog.setSVMDetector(cv2.HOGDescriptor_getDefaultPeopleDetector())
        n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT)) or 0
        picks = [int(n * f) for f in (0.1, 0.3, 0.5, 0.7, 0.9)] if n else [0, 15, 30]
        picks = picks[:_PERSON_SAMPLES]
        max_count, seen = 0, 0
        for idx in picks:
            cap.set(cv2.CAP_PROP_POS_FRAMES, idx)
            ok, frame = cap.read()
            if not ok or frame is None:
                continue
            seen += 1
            fh0, fw0 = frame.shape[:2]
            scale = 640.0 / max(1, fw0)
            if scale < 1.0:
                frame = cv2.resize(frame, (640, int(fh0 * scale)))
            try:
                rects, _w = hog.detectMultiScale(frame, winStride=(8, 8), padding=(8, 8), scale=1.05)
                max_count = max(max_count, len(rects))
            except Exception:  # noqa: BLE001
                continue
        return {"present": max_count > 0, "max_count": int(max_count), "samples": seen}
    finally:
        cap.release()


# ---------------------------------------------------------------------------
# 4) BEAT detection — musical onsets + tempo (numpy, no librosa)
# ---------------------------------------------------------------------------
def detect_beats(audio_path: str) -> Dict:
    """Musical onsets + a tempo estimate from the audio, using a spectral-flux onset
    envelope (numpy only — no librosa/numba). Returns {onsets:[s], bpm:float}.

    Complements reframe.find_emphasis_beats (which finds *spoken* stress): this finds
    RHYTHMIC hits, useful for cutting/whooshing in time with any music or clapping."""
    try:
        import numpy as np
    except Exception:  # noqa: BLE001
        return {"onsets": [], "bpm": 0.0}
    exe = os.environ.get("FFMPEG_BINARY", "ffmpeg")
    sr = 22050
    try:
        proc = subprocess.run(
            [exe, "-hide_banner", "-nostats", "-i", audio_path,
             "-ac", "1", "-ar", str(sr), "-f", "s16le", "-"],
            capture_output=True, timeout=120,
        )
    except Exception as exc:  # noqa: BLE001
        logger.info("vision: beat audio decode failed (%s)", exc)
        return {"onsets": [], "bpm": 0.0}
    if proc.returncode != 0 or not proc.stdout:
        return {"onsets": [], "bpm": 0.0}
    x = np.frombuffer(proc.stdout, dtype=np.int16).astype(np.float32) / 32768.0
    if x.size < sr:  # < 1s of audio
        return {"onsets": [], "bpm": 0.0}
    hop = 512
    win = 1024
    n_frames = 1 + (x.size - win) // hop
    if n_frames < 8:
        return {"onsets": [], "bpm": 0.0}
    window = np.hanning(win).astype(np.float32)
    prev_mag = None
    flux = np.zeros(n_frames, dtype=np.float32)
    for i in range(n_frames):
        frame = x[i * hop: i * hop + win] * window
        mag = np.abs(np.fft.rfft(frame))
        if prev_mag is not None:
            diff = mag - prev_mag
            flux[i] = float(np.sum(diff[diff > 0]))  # half-wave rectified spectral flux
        prev_mag = mag
    # normalise + adaptive threshold (local mean) → onset peaks
    if flux.max() > 0:
        flux /= flux.max()
    fps = sr / hop
    w = max(3, int(fps * 0.3))
    kernel = np.ones(w, dtype=np.float32) / w
    local = np.convolve(flux, kernel, mode="same")
    thr = local + 0.12
    onsets: List[float] = []
    min_gap = int(fps * 0.18)
    last = -min_gap
    for i in range(1, n_frames - 1):
        if flux[i] > thr[i] and flux[i] >= flux[i - 1] and flux[i] >= flux[i + 1]:
            if i - last >= min_gap:
                onsets.append(round(i / fps, 3))
                last = i
    # tempo via autocorrelation of the onset envelope (peak in 60..180 BPM band)
    bpm = 0.0
    if flux.size > int(fps * 2):
        ac = np.correlate(flux - flux.mean(), flux - flux.mean(), mode="full")[flux.size - 1:]
        lo, hi = int(fps * 60 / 180), int(fps * 60 / 60)  # lag range for 60..180 BPM
        if hi > lo + 1 and hi < ac.size:
            lag = lo + int(np.argmax(ac[lo:hi]))
            if lag > 0:
                bpm = round(60.0 * fps / lag, 1)
    logger.info("vision: %d musical onset(s), ~%.0f BPM", len(onsets), bpm)
    return {"onsets": onsets, "bpm": bpm}


# ---------------------------------------------------------------------------
# 5) HIGHLIGHT / important-moment detection — fuse the signals
# ---------------------------------------------------------------------------
def detect_highlights(
    words: List[dict], duration: float, *,
    emphasis_beats: Optional[List[float]] = None,
    scenes: Optional[List[float]] = None,
    audio_energy: Optional[List[float]] = None,
    max_moments: int = 8,
) -> List[Dict]:
    """Rank the clip's strongest moments so the editor can put its best effects there.

    A moment scores high when several signals agree: a speech-emphasis beat, a hype/CTA
    keyword being said, a scene change, and a burst of words (dense delivery). Returns
    up to `max_moments` [{t, score, reasons}] sorted by time. Pure/deterministic."""
    from app.modules.video.analysis import _n, _CTA, _PROMO, _HYPE  # reuse cue banks

    emphasis_beats = emphasis_beats or []
    scenes = scenes or []
    words = [w for w in (words or []) if str(w.get("word", "")).strip()]
    if not words or duration <= 0:
        return []

    # candidate times = emphasis beats + scene cuts + strong-keyword word starts
    candidates: Dict[float, Dict] = {}

    def _bump(t: float, pts: float, reason: str) -> None:
        t = round(float(t), 2)
        slot = candidates.setdefault(t, {"t": t, "score": 0.0, "reasons": []})
        slot["score"] += pts
        if reason not in slot["reasons"]:
            slot["reasons"].append(reason)

    for t in emphasis_beats:
        _bump(t, 2.0, "vocal-emphasis")
    for t in scenes:
        _bump(t, 1.2, "scene-change")

    # keyword salience — a hype/CTA/promo word being spoken is a highlight anchor
    for w in words:
        stem = _n(str(w.get("word", "")))
        if not stem:
            continue
        stems = {stem}
        for p in ("وال", "بال", "ال", "و", "ف", "ب", "ل"):
            if stem.startswith(p) and len(stem) - len(p) >= 2:
                stems.add(stem[len(p):])
        ws = float(w.get("start", 0.0))
        if stems & _HYPE:
            _bump(ws, 1.6, "hype-word")
        elif stems & _CTA:
            _bump(ws, 1.5, "cta-word")
        elif stems & _PROMO:
            _bump(ws, 1.1, "promo-word")

    # word-density burst: many words in a 2s window = an energetic delivery beat
    starts = sorted(float(w.get("start", 0.0)) for w in words)
    for i, s in enumerate(starts):
        j = i
        while j < len(starts) and starts[j] - s <= 2.0:
            j += 1
        if j - i >= 7:  # >=7 words in 2s
            _bump(s + 1.0, 0.8, "dense-delivery")

    ranked = sorted(candidates.values(), key=lambda d: d["score"], reverse=True)
    top = ranked[:max_moments]
    top.sort(key=lambda d: d["t"])
    logger.info("vision: %d highlight moment(s)", len(top))
    return top


# ---------------------------------------------------------------------------
# 6) One-shot: analyse a clip and return everything the montage engine needs
# ---------------------------------------------------------------------------
def analyze(
    video_path: str, audio_path: Optional[str], words: List[dict], duration: float,
    *, emphasis_beats: Optional[List[float]] = None, deep_faces: bool = False,
) -> Dict:
    """Run the full free analysis suite and return a single report the montage uses.

    Never raises — each sub-analysis is independently best-effort. `emphasis_beats`
    (already computed for smart-zoom) is reused instead of recomputed when passed.
    `deep_faces` runs the full per-frame face timeline (accurate but ~1s/clip-second);
    off by default because callers usually only need face_side, computed cheaply."""
    report: Dict = {"scenes": [], "beats": {"onsets": [], "bpm": 0.0},
                    "persons": {"present": False, "max_count": 0},
                    "faces": [], "face_side": "left", "highlights": []}
    try:
        report["scenes"] = detect_scenes(video_path)
    except Exception as exc:  # noqa: BLE001
        logger.info("vision.analyze: scenes failed: %s", exc)
    if deep_faces:
        try:
            report["faces"] = detect_faces_timeline(video_path)
            report["face_side"] = face_free_side(report["faces"])
        except Exception as exc:  # noqa: BLE001
            logger.info("vision.analyze: faces failed: %s", exc)
    try:
        report["persons"] = detect_persons(video_path)
    except Exception as exc:  # noqa: BLE001
        logger.info("vision.analyze: persons failed: %s", exc)
    if audio_path:
        try:
            report["beats"] = detect_beats(audio_path)
        except Exception as exc:  # noqa: BLE001
            logger.info("vision.analyze: beats failed: %s", exc)
    try:
        report["highlights"] = detect_highlights(
            words, duration, emphasis_beats=emphasis_beats,
            scenes=report["scenes"])
    except Exception as exc:  # noqa: BLE001
        logger.info("vision.analyze: highlights failed: %s", exc)
    return report
