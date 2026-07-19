"""Whisper transcriber — free, local, word-level timestamps for captions.

Uses faster-whisper (CTranslate2) when available: it runs large-v3 on a plain
CPU at int8 with far better Arabic accuracy than the old `tiny` model, and is
several times faster/lighter than openai-whisper. Falls back to openai-whisper
if faster-whisper isn't installed. The model is loaded lazily and cached per
(size, compute) so repeated jobs don't reload it.

Tune via env:
  WHISPER_MODEL       model size (default 'large-v3'; use 'medium'/'small' for speed)
  WHISPER_DEVICE      'cpu' (default) or 'cuda' if a GPU is present
  WHISPER_COMPUTE     compute type (default 'int8' on cpu, 'float16' on cuda)
"""
from __future__ import annotations

import os
from typing import Dict, List, Tuple

from app.core.errors import ConfigurationError, ProviderError
from app.core.logging import get_logger
from app.domain.ports.media import WordTiming

logger = get_logger(__name__)

# Cache by (backend, size, device, compute) so we never reload the same model.
_MODEL_CACHE: Dict[Tuple[str, str, str, str], object] = {}

# Keep model weights INSIDE the project (backend/models/whisper) so the whole
# thing is portable — copy the folder to another machine and the model comes
# with it, no re-download. Override with WHISPER_DOWNLOAD_ROOT if needed.
_BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
_root = os.getenv("WHISPER_DOWNLOAD_ROOT", os.path.join("models", "whisper"))
# Resolve a relative root against backend/ so it works from any CWD / machine.
_MODELS_ROOT = _root if os.path.isabs(_root) else os.path.join(_BACKEND_DIR, _root)

# A short primer in Egyptian colloquial biases Whisper's spelling toward the
# dialect (ازيك/عايز/عشان/بتاع…) instead of formal MSA, and toward common
# marketing/education vocabulary. Override per-deployment with WHISPER_PROMPT_AR.
_EGYPTIAN_PROMPT = (
    "ده كلام باللهجة المصرية العامية. يلا بينا نتكلم بصراحة عن الشغل والفلوس "
    "والبيزنس والتعليم والسوشيال ميديا. إزيك عامل إيه؟ عايزين نكبّر المشروع "
    "ونوصل للناس بالذكاء الاصطناعي."
)


def _initial_prompt(language: str) -> str:
    """Dialect/vocabulary primer for Whisper. Empty for non-Arabic."""
    override = os.getenv("WHISPER_PROMPT_AR")
    if override is not None:
        return override
    return _EGYPTIAN_PROMPT if str(language).startswith("ar") else ""


# Hints that a transcription failure was GPU-specific, so we can retry on CPU.
_CUDA_ERR_HINTS = ("cublas", "cudnn", "cuda", "gpu", "libcu", "cufft")
_CUDA_DLLS_REGISTERED = False


def _register_cuda_dll_dirs() -> None:
    """ctranslate2 needs cuBLAS + cuDNN DLLs at runtime. The `nvidia-*-cu12` pip
    wheels drop them under site-packages/nvidia/*/bin, which is NOT on Windows'
    default DLL search path. add_dll_directory alone isn't always honoured by the C
    extension, so we ALSO prepend the dirs to PATH and pre-load the key DLLs by full
    path (once loaded, ctranslate2's later `LoadLibrary("cublas64_12.dll")` finds the
    in-memory module). No-op on non-Windows."""
    global _CUDA_DLLS_REGISTERED
    if _CUDA_DLLS_REGISTERED or os.name != "nt":
        return
    try:
        import glob
        import site

        roots = list(site.getsitepackages())
        try:
            roots.append(site.getusersitepackages())
        except Exception:  # noqa: BLE001
            pass
        bin_dirs: List[str] = []
        for sp in roots:
            for d in glob.glob(os.path.join(sp, "nvidia", "*", "bin")):
                if os.path.isdir(d) and d not in bin_dirs:
                    bin_dirs.append(d)
        for d in bin_dirs:
            try:
                os.add_dll_directory(d)  # type: ignore[attr-defined]
            except Exception:  # noqa: BLE001
                pass
            os.environ["PATH"] = d + os.pathsep + os.environ.get("PATH", "")
        # Pre-load in dependency order: cublasLt before cublas; cudnn last.
        import ctypes

        preferred = ["cublasLt64_12.dll", "cublas64_12.dll", "cudnn64_9.dll"]
        seen = set()
        for name in preferred:
            for d in bin_dirs:
                p = os.path.join(d, name)
                if os.path.exists(p) and p not in seen:
                    seen.add(p)
                    try:
                        ctypes.WinDLL(p)  # type: ignore[attr-defined]
                    except Exception:  # noqa: BLE001
                        pass
        if bin_dirs:
            logger.info("Registered %d CUDA DLL dir(s) for whisper GPU.", len(bin_dirs))
    except Exception:  # noqa: BLE001
        pass
    _CUDA_DLLS_REGISTERED = True


class WhisperTranscriber:
    name = "whisper"

    def __init__(self, model_size: str | None = None):
        # Default to large-v3 — accurate Egyptian/Arabic captions on CPU via int8.
        self.model_size = model_size or os.getenv("WHISPER_MODEL", "large-v3")
        # Auto-pick cuda/float16 on a usable GPU, else cpu/int8 — so a fresh clone
        # runs fast on this RTX box AND still works on a GPU-less laptop with no
        # .env edit. WHISPER_DEVICE=cpu|cuda in .env forces one; 'auto' decides.
        from app.core.hardware import resolve_whisper_device
        self.device, self.compute_type = resolve_whisper_device()

    # ---- backend loaders -------------------------------------------------
    def _load_faster(self, device: str, compute: str):
        key = ("faster", self.model_size, device, compute)
        if key in _MODEL_CACHE:
            return _MODEL_CACHE[key]
        if device == "cuda":
            _register_cuda_dll_dirs()
        from faster_whisper import WhisperModel  # lazy
        os.makedirs(_MODELS_ROOT, exist_ok=True)
        # Prefer a FLAT, symlink-free local model dir (models/whisper/<size>/model.bin)
        # if present. Portable bundles ship this so we don't depend on the HF cache's
        # blobs/snapshots symlinks — those don't survive being zipped and copied to
        # another machine. On a normal dev box this dir is absent, so we fall back to
        # the model id and HF downloads into download_root as before.
        flat_dir = os.path.join(_MODELS_ROOT, self.model_size)
        model_ref = flat_dir if os.path.exists(os.path.join(flat_dir, "model.bin")) else self.model_size
        logger.info(
            "Loading faster-whisper '%s' (device=%s, compute=%s) from %s...",
            model_ref, device, compute, _MODELS_ROOT,
        )
        model = WhisperModel(
            model_ref, device=device, compute_type=compute,
            download_root=_MODELS_ROOT,
        )
        _MODEL_CACHE[key] = model
        return model

    def _load_openai(self):
        key = ("openai", self.model_size, self.device, self.compute_type)
        if key in _MODEL_CACHE:
            return _MODEL_CACHE[key]
        import whisper  # lazy
        os.makedirs(_MODELS_ROOT, exist_ok=True)
        logger.info("Loading openai-whisper '%s' from %s...", self.model_size, _MODELS_ROOT)
        model = whisper.load_model(self.model_size, download_root=_MODELS_ROOT)
        _MODEL_CACHE[key] = model
        return model

    # ---- transcription ---------------------------------------------------
    def transcribe(self, audio_path: str, language: str = "ar") -> List[WordTiming]:
        try:
            import faster_whisper  # noqa: F401
            return self._transcribe_faster(audio_path, language)
        except ImportError:
            pass  # fall back to openai-whisper below
        try:
            import whisper  # noqa: F401
        except ImportError as exc:
            raise ConfigurationError(
                "No Whisper backend installed. Run: pip install faster-whisper"
            ) from exc
        return self._transcribe_openai(audio_path, language)

    def _transcribe_faster(self, audio_path: str, language: str) -> List[WordTiming]:
        try:
            return self._run_faster(self.device, self.compute_type, audio_path, language)
        except Exception as exc:  # noqa: BLE001
            msg = str(exc).lower()
            # GPU missing its CUDA libs (or no GPU) → transparently retry on CPU so a
            # render never dies just because this machine can't do CUDA.
            if self.device == "cuda" and any(h in msg for h in _CUDA_ERR_HINTS):
                logger.warning("Whisper GPU path failed (%s); retrying on CPU int8.", exc)
                try:
                    return self._run_faster("cpu", "int8", audio_path, language)
                except Exception as exc2:  # noqa: BLE001
                    raise ProviderError(f"Whisper transcription failed: {exc2}") from exc2
            raise ProviderError(f"Whisper transcription failed: {exc}") from exc

    def _run_faster(self, device: str, compute: str, audio_path: str, language: str) -> List[WordTiming]:
        model = self._load_faster(device, compute)
        # Tuned decoding — the defaults are why Arabic came out wrong:
        #  • vad_filter (Silero VAD) strips silence → kills hallucinated phrases on
        #    non-speech, the #1 source of junk Arabic captions.
        #  • condition_on_previous_text=False stops one wrong word from poisoning the
        #    rest of the clip (Whisper's notorious Arabic repetition loops).
        #  • temperature ladder retries a bad segment instead of emitting garbage.
        #  • initial_prompt biases spelling toward Egyptian colloquial.
        opts = dict(
            language=language,
            task="transcribe",
            word_timestamps=True,
            beam_size=int(os.getenv("WHISPER_BEAM", "5")),
            temperature=[0.0, 0.2, 0.4, 0.6, 0.8, 1.0],
            vad_filter=os.getenv("WHISPER_VAD", "1") not in ("0", "false", "False"),
            vad_parameters={"min_silence_duration_ms": 400},
            condition_on_previous_text=False,
            no_speech_threshold=0.6,
            compression_ratio_threshold=2.4,
            log_prob_threshold=-1.0,
        )
        prompt = _initial_prompt(language)
        if prompt:
            opts["initial_prompt"] = prompt
        segments, _info = model.transcribe(audio_path, **opts)
        words: List[WordTiming] = []
        for segment in segments:  # generator — the real work (encode) happens here
            for w in (segment.words or []):
                text = (w.word or "").strip()
                if text:
                    words.append(WordTiming(word=text, start=float(w.start), end=float(w.end)))
        return words

    def _transcribe_openai(self, audio_path: str, language: str) -> List[WordTiming]:
        model = self._load_openai()
        try:
            result = model.transcribe(audio_path, word_timestamps=True, language=language)
        except Exception as exc:  # noqa: BLE001
            raise ProviderError(f"Whisper transcription failed: {exc}") from exc
        words: List[WordTiming] = []
        for segment in result.get("segments", []):
            for w in segment.get("words", []):
                text = w["word"].strip()
                if text:
                    words.append(WordTiming(word=text, start=float(w["start"]), end=float(w["end"])))
        return words
