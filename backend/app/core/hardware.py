"""Hardware auto-detection — pick the fastest safe compute path for THIS machine.

The whole point: the same code ships to a beefy GPU workstation and a plain
laptop and *just works* on both. We detect an NVIDIA GPU once at startup and:

  • Whisper  → 'cuda'/float16 when a usable GPU is present, else 'cpu'/int8.
  • Video    → the composer already probes ffmpeg for h264_nvenc on its own and
               falls back to libx264, so here we only surface it for the log.

Detection is deliberately conservative: we only say "cuda" when BOTH the driver
(nvidia-smi) AND the CUDA runtime libraries are actually loadable. If anything is
off we fall back to CPU — and even then the Whisper transcriber has a second
runtime CPU-retry, so a wrong guess never kills a render.

`WHISPER_DEVICE` in .env overrides the guess: set it to 'cpu' or 'cuda' to force
one, or leave it 'auto' (the default) to let this module decide.
"""
from __future__ import annotations

import functools
import os
import subprocess
from dataclasses import dataclass
from typing import Optional, Tuple

from app.core.logging import get_logger

logger = get_logger(__name__)


@dataclass(frozen=True)
class GpuInfo:
    available: bool
    name: Optional[str] = None
    memory_mb: Optional[int] = None
    driver: Optional[str] = None
    # cuda runtime (cuBLAS/cuDNN) actually loadable → Whisper can use the GPU.
    cuda_runtime: bool = False


def _query_nvidia_smi() -> Optional[GpuInfo]:
    """Ask the NVIDIA driver about the first GPU. None if no driver/GPU."""
    try:
        out = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=name,memory.total,driver_version",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=6,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if out.returncode != 0 or not out.stdout.strip():
        return None
    first = out.stdout.strip().splitlines()[0]
    parts = [p.strip() for p in first.split(",")]
    name = parts[0] if parts else None
    try:
        mem = int(float(parts[1])) if len(parts) > 1 else None
    except (ValueError, IndexError):
        mem = None
    driver = parts[2] if len(parts) > 2 else None
    return GpuInfo(available=True, name=name, memory_mb=mem, driver=driver)


def _cuda_runtime_loadable() -> bool:
    """True if ctranslate2 can actually see a CUDA device (libs + driver OK).

    Best-effort: registers the pip-wheel CUDA DLL dirs first (same as the Whisper
    path does), then asks ctranslate2. If ctranslate2 isn't installed we can't be
    sure, so we return False and stay on CPU — safe by default.
    """
    try:
        # Reuse the exact DLL-dir registration the transcriber relies on so the
        # probe and the real run agree on whether CUDA is reachable.
        from app.providers.speech.whisper_asr import _register_cuda_dll_dirs
        _register_cuda_dll_dirs()
    except Exception:  # noqa: BLE001
        pass
    try:
        import ctranslate2  # lazy — only present with the media extras installed

        return int(ctranslate2.get_cuda_device_count()) > 0
    except Exception:  # noqa: BLE001
        return False


@functools.lru_cache(maxsize=1)
def detect_gpu() -> GpuInfo:
    """Detect the NVIDIA GPU + CUDA runtime once, cached for the process."""
    info = _query_nvidia_smi()
    if info is None:
        return GpuInfo(available=False)
    runtime = _cuda_runtime_loadable()
    return GpuInfo(
        available=True,
        name=info.name,
        memory_mb=info.memory_mb,
        driver=info.driver,
        cuda_runtime=runtime,
    )


@functools.lru_cache(maxsize=1)
def resolve_whisper_device() -> Tuple[str, str]:
    """Return (device, compute_type) for Whisper on THIS machine.

    Honours an explicit WHISPER_DEVICE=cpu|cuda; otherwise ('auto', default)
    picks cuda/float16 when a usable GPU is present, else cpu/int8.
    """
    def _compute(default: str) -> str:
        # A blank WHISPER_COMPUTE= in .env means "auto" — fall back to the default.
        return (os.getenv("WHISPER_COMPUTE") or "").strip() or default

    forced = (os.getenv("WHISPER_DEVICE") or "auto").strip().lower()
    if forced == "cuda":
        return "cuda", _compute("float16")
    if forced == "cpu":
        return "cpu", _compute("int8")

    # auto
    gpu = detect_gpu()
    if gpu.available and gpu.cuda_runtime:
        return "cuda", _compute("float16")
    return "cpu", _compute("int8")


def log_hardware_summary() -> None:
    """One friendly line at startup so the operator sees what will be used."""
    gpu = detect_gpu()
    device, compute = resolve_whisper_device()
    if gpu.available:
        mem = f"{gpu.memory_mb} MiB" if gpu.memory_mb else "?"
        logger.info(
            "GPU detected: %s (%s, driver %s). CUDA runtime: %s.",
            gpu.name or "NVIDIA GPU", mem, gpu.driver or "?",
            "usable" if gpu.cuda_runtime else "NOT loadable (using CPU)",
        )
    else:
        logger.info("No NVIDIA GPU detected — running on CPU.")
    logger.info(
        "Whisper (captions) → device=%s compute=%s. "
        "Video encode auto-picks h264_nvenc when ffmpeg supports it, else libx264.",
        device, compute,
    )
