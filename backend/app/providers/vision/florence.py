"""Florence-2 vision captioner adapter — MIT-licensed, free, local.

Lazily imports torch + transformers so the rest of the app runs fine with
neither installed. Weights load from VISION_MODEL_DIR (local_files_only
first; falls back to downloading into that same dir) so model weights stay
INSIDE the project folder — the founder's standing portability rule, same
pattern as backend/app/providers/speech/whisper_asr.py.

Never raises out of this module in a way the factory can't catch: the
factory in app/providers/vision/__init__.py wraps construction in a broad
except and returns None on any failure (missing deps, missing weights, GPU
OOM, ...).
"""
from __future__ import annotations

import os
from typing import List

from app.core.logging import get_logger

logger = get_logger(__name__)

_MODEL_ID = "microsoft/Florence-2-large"

# Resolve a relative VISION_MODEL_DIR against backend/ so it works from any
# CWD / machine, exactly like whisper_asr.py's _MODELS_ROOT.
_BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))


def _resolve_model_dir() -> str:
    root = os.getenv("VISION_MODEL_DIR", os.path.join("models", "vision"))
    return root if os.path.isabs(root) else os.path.join(_BACKEND_DIR, root)


def _max_frames() -> int:
    try:
        return max(1, int(os.getenv("VISION_MAX_FRAMES", "32")))
    except ValueError:
        return 32


class FlorenceCaptioner:
    name = "florence"

    def __init__(self) -> None:
        import torch
        from transformers import AutoModelForCausalLM, AutoProcessor

        self._torch = torch
        model_dir = _resolve_model_dir()
        os.makedirs(model_dir, exist_ok=True)

        self.device = "cuda" if torch.cuda.is_available() else "cpu"
        self.dtype = torch.float16 if self.device == "cuda" else torch.float32

        try:
            # Portable path: weights already sitting inside the project folder —
            # never touch the network.
            model = AutoModelForCausalLM.from_pretrained(
                model_dir, local_files_only=True, trust_remote_code=True, torch_dtype=self.dtype,
            )
            processor = AutoProcessor.from_pretrained(
                model_dir, local_files_only=True, trust_remote_code=True,
            )
        except Exception:  # noqa: BLE001 — no local copy yet, fetch it
            logger.info(
                "Florence-2 weights not found locally in %s — downloading '%s'...",
                model_dir, _MODEL_ID,
            )
            model = AutoModelForCausalLM.from_pretrained(
                _MODEL_ID, cache_dir=model_dir, trust_remote_code=True, torch_dtype=self.dtype,
            )
            processor = AutoProcessor.from_pretrained(
                _MODEL_ID, cache_dir=model_dir, trust_remote_code=True,
            )

        self.model = model.to(self.device).eval()
        self.processor = processor

    # ---- inference ---------------------------------------------------
    def _run_task(self, image, task: str) -> dict:
        inputs = self.processor(text=task, images=image, return_tensors="pt").to(
            self.device, self.dtype
        )
        generated_ids = self.model.generate(
            input_ids=inputs["input_ids"],
            pixel_values=inputs["pixel_values"],
            max_new_tokens=1024,
            num_beams=3,
            do_sample=False,
        )
        text = self.processor.batch_decode(generated_ids, skip_special_tokens=False)[0]
        return self.processor.post_process_generation(
            text, task=task, image_size=(image.width, image.height)
        )

    def caption_frames(self, video_path: str, times: List[float]) -> List[dict]:
        """Best-effort per frame: a frame that fails to read/decode/caption is
        skipped rather than aborting the whole batch."""
        import cv2
        from PIL import Image

        sampled = list(times)[: _max_frames()]
        results: List[dict] = []

        cap = cv2.VideoCapture(video_path)
        try:
            for t in sampled:
                try:
                    cap.set(cv2.CAP_PROP_POS_MSEC, max(0.0, t) * 1000.0)
                    ok, frame = cap.read()
                    if not ok or frame is None:
                        continue
                    rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                    image = Image.fromarray(rgb)

                    caption_out = self._run_task(image, "<MORE_DETAILED_CAPTION>")
                    caption = str(caption_out.get("<MORE_DETAILED_CAPTION>", "")).strip()

                    od_out = self._run_task(image, "<OD>")
                    labels = list(od_out.get("<OD>", {}).get("labels", []))
                    objects: List[str] = []
                    for label in labels:
                        if label not in objects:
                            objects.append(label)

                    results.append({"t": t, "caption": caption, "objects": objects})
                except Exception as exc:  # noqa: BLE001 — best-effort, never raise
                    logger.info("vision captioner skipped frame at t=%.2f (%s)", t, exc)
                    continue
        finally:
            cap.release()

        return results

    def unload(self) -> None:
        """Free GPU memory. The 8 GB budget requires models run sequentially,
        so the caller unloads Florence before loading the next model."""
        try:
            del self.model
        except Exception:  # noqa: BLE001
            pass
        self.model = None
        if self._torch.cuda.is_available():
            self._torch.cuda.empty_cache()
