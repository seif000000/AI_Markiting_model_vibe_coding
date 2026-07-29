"""Facial emotion / expression analysis (free, MIT-licensed, offline).

An editor reacts to the speaker's FACE: a wide-eyed "مستحيل!" gets a 😮, a big grin
gets a 😄, a hard "خلاص كفاية" gets a 🔥. This reads that expression so the montage
can drop the RIGHT reaction, not a random one.

Model: `emotion-ferplus-8.onnx` from the ONNX Model Zoo (MIT license) — a tiny 35 MB
net that takes a 64×64 grayscale face crop and returns 8 emotion scores. Bundled under
`backend/models/emotion/` so the feature is fully portable; override EMOTION_MODEL_FILE.
Faces are found with the same YuNet detector the reframe path already uses.

BEST-EFFORT everywhere: no model / no onnxruntime / no face → empty result, never an
error. Heavy imports (cv2, onnxruntime, numpy) are lazy so the API stays light.
"""
from __future__ import annotations

import os
from typing import Dict, List, Optional, Tuple

from app.core.logging import get_logger

logger = get_logger(__name__)

# FER+ output order (fixed by the model).
_LABELS = ["neutral", "happiness", "surprise", "sadness",
           "anger", "disgust", "fear", "contempt"]

# Emotion → the emoji a pro would pop for it (builtin sticker ids in modules/video/overlays).
# Only the expressive emotions get a reaction; neutral stays clean (no sticker spam).
_EMOTION_EMOJI = {
    "happiness": "laugh",
    "surprise": "mindblown",
    "anger": "fire",
    "fear": "warning",
    "sadness": "cry",
    "disgust": "warning",
    "contempt": "eyes",
}

_SESSION = None  # cached onnxruntime session


def model_path() -> Optional[str]:
    """Absolute path to the bundled FER+ ONNX model, or None if not present."""
    override = os.getenv("EMOTION_MODEL_FILE")
    if override and os.path.exists(override):
        return override
    here = os.path.dirname(os.path.abspath(__file__))          # backend/app/modules/video
    root = os.path.abspath(os.path.join(here, "..", "..", ".."))  # backend/
    cand = os.path.join(root, "models", "emotion", "emotion-ferplus-8.onnx")
    return cand if os.path.exists(cand) else None


def _session():
    """Load (once) + cache the onnxruntime session. None if unavailable."""
    global _SESSION
    if _SESSION is not None:
        return _SESSION or None
    mp = model_path()
    if not mp:
        logger.info("emotion: no model bundled (models/emotion/…onnx) — skipping")
        _SESSION = False
        return None
    try:
        import onnxruntime as ort
        _SESSION = ort.InferenceSession(mp, providers=["CPUExecutionProvider"])
        return _SESSION
    except Exception as exc:  # noqa: BLE001
        logger.info("emotion: onnxruntime load failed (%s) — skipping", exc)
        _SESSION = False
        return None


def _softmax(v):
    import numpy as np
    e = np.exp(v - np.max(v))
    return e / (e.sum() + 1e-9)


def classify_face(gray_face) -> Optional[Tuple[str, float]]:
    """Run FER+ on a 64×64-ish grayscale face crop → (emotion, confidence). None on error."""
    sess = _session()
    if sess is None:
        return None
    try:
        import cv2
        import numpy as np
        face = cv2.resize(gray_face, (64, 64)).astype("float32")
        inp = face.reshape(1, 1, 64, 64)
        out = sess.run(None, {sess.get_inputs()[0].name: inp})[0][0]
        probs = _softmax(np.asarray(out, dtype="float32"))
        idx = int(np.argmax(probs))
        return _LABELS[idx], float(probs[idx])
    except Exception as exc:  # noqa: BLE001
        logger.info("emotion: inference failed (%s)", exc)
        return None


def detect_emotions(
    video_path: str, times: Optional[List[float]] = None, rotate: int = 0,
    *, max_probes: int = 10, min_conf: float = 0.45,
) -> List[Dict]:
    """Sample the speaker's face at the given `times` (s) and label each expression.

    Returns [{t, emotion, conf, emoji}] for probes where a face was found AND the
    expression is confident + non-neutral (so we only react to real expressions).
    If `times` is None, samples evenly across the clip. Empty on any error."""
    mp = model_path()
    if not mp or _session() is None:
        return []
    try:
        import cv2
    except Exception:  # noqa: BLE001
        return []
    from app.providers.video import reframe as rf

    face_model = rf.model_path()
    if not face_model:
        return []
    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        return []
    try:
        fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
        n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT)) or 0
        dur = (n / fps) if (n and fps) else 0.0
        if not times:
            if dur <= 0:
                return []
            times = [dur * f for f in (0.15, 0.3, 0.45, 0.6, 0.75, 0.9)]
        times = sorted(set(round(t, 2) for t in times if t >= 0))[:max_probes]
        detector = cv2.FaceDetectorYN.create(face_model, "", (320, 320), score_threshold=0.6)
        out: List[Dict] = []
        for t in times:
            cap.set(cv2.CAP_PROP_POS_FRAMES, int(round(t * fps)))
            ok, frame = cap.read()
            if not ok or frame is None:
                continue
            if rotate:
                frame = rf._cv_rotate(frame, rotate)
            h, w = frame.shape[:2]
            detector.setInputSize((w, h))
            try:
                _, faces = detector.detect(frame)
            except Exception:  # noqa: BLE001
                continue
            if faces is None or not len(faces):
                continue
            # strongest face
            best, best_score = None, -1.0
            for f in faces:
                score = float(f[2]) * float(f[3])
                if score > best_score:
                    best_score, best = score, f
            fx, fy, fw, fh = (max(0, int(best[0])), max(0, int(best[1])),
                              int(best[2]), int(best[3]))
            crop = frame[fy:fy + fh, fx:fx + fw]
            if crop.size == 0:
                continue
            gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
            res = classify_face(gray)
            if not res:
                continue
            emotion, conf = res
            if conf < min_conf or emotion == "neutral":
                continue
            out.append({"t": round(t, 2), "emotion": emotion, "conf": round(conf, 3),
                        "emoji": _EMOTION_EMOJI.get(emotion)})
        if out:
            logger.info("emotion: %d expressive moment(s): %s",
                        len(out), ", ".join(f"{o['emotion']}@{o['t']}s" for o in out[:6]))
        return out
    finally:
        cap.release()
