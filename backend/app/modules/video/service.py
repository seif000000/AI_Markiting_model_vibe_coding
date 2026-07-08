"""Video agent service — orchestrates the async render job.

Pipeline (script → video):
  1. (optional) LLM cleans the script into pure spoken voiceover text.
  2. TTS synthesizes the voiceover (edge-tts free / elevenlabs premium).
  3. Whisper transcribes it to word-level timestamps.
  4. The composer renders a captioned video for EACH requested format.

Heavy deps (moviepy/whisper/edge-tts) are only touched inside the background job,
so the API and this module import even where they aren't installed.
"""
from __future__ import annotations

import asyncio
import os
from typing import List, Optional

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.core.errors import BadRequestError, ForbiddenError, NotFoundError
from app.core.json_utils import extract_json
from app.core.logging import get_logger
from app.infrastructure.models.video import VideoJob
from app.infrastructure.repositories.video_repo import VideoJobRepository
from app.modules.projects.service import ProjectService
from app.modules.video import formats as fmt
from app.providers.llm.gateway import get_llm_gateway
from app.providers.speech.synthesizer import resolve_synthesizer
from app.providers.speech.whisper_asr import WhisperTranscriber
from app.providers.stock.pexels import PexelsProvider
from app.providers.video.composer import MoviePyComposer

logger = get_logger(__name__)

_CLEAN_SYSTEM = (
    "You extract ONLY the spoken voiceover text from a video script. Keep the "
    "original spoken words verbatim (including dialect/colloquial forms — do NOT "
    "translate or formalize). Remove all visual cues, camera/SFX directions, "
    "labels (Hook/CTA), timestamps and actor names. Output one flowing paragraph, "
    "nothing else."
)

# For Egyptian voices we don't just preserve the text — we rewrite the spoken
# lines into natural, everyday Egyptian colloquial (عامية مصرية) so the neural
# voice sounds 100% Egyptian, never Modern-Standard/formal.
_EGYPTIAN_SYSTEM = (
    "أنت كاتب سكريبت مصري محترف. حوّل النص اللي جايلك لكلام منطوق بالعامية المصرية "
    "الطبيعية زي ما المصريين بيتكلموا في الشارع بالظبط — مش فصحى ولا أي لهجة تانية. "
    "شيل أي إشارات إخراج أو عناوين (Hook/CTA) أو مؤثرات أو أسماء ممثلين، وسيب الكلام "
    "المنطوق بس. حافظ على نفس المعنى والرسالة، بس اللهجة لازم تبقى مصرية ١٠٠٪ وسلسة "
    "للنطق. رجّع فقرة واحدة بالعامية المصرية بس، من غير أي شرح أو كلام زيادة."
)

_BROLL_SYSTEM = (
    "You are a video art director choosing stock b-roll. Given a voiceover script, "
    "output ONLY a JSON array of 4-6 short ENGLISH stock-footage search phrases "
    "(2-4 words each) that visually represent the message — concrete, filmable "
    "scenes (people, places, actions), never abstract words. Example: "
    '["student studying laptop","online video call teacher","happy graduate","typing on phone"]. '
    "JSON array only, no prose."
)


class VideoService:
    def __init__(self, session: AsyncSession):
        self.session = session
        self.jobs = VideoJobRepository(session)
        self.projects = ProjectService(session)

    async def submit(self, workspace_id: str, project_id: str, recipe: dict) -> VideoJob:
        await self.projects.get_scoped(workspace_id, project_id)  # tenant check
        # Validate formats early so bad input fails fast (before the job runs).
        try:
            for f in recipe.get("formats", ["9:16"]):
                fmt.resolve(f)
        except ValueError as exc:
            raise BadRequestError(str(exc)) from exc
        return await self.jobs.add(
            VideoJob(workspace_id=workspace_id, project_id=project_id, status="pending", recipe=recipe)
        )

    async def submit_upload(self, workspace_id: str, project_id: str, file, opts: dict) -> VideoJob:
        """Save an uploaded video and queue a caption+effects job for it."""
        import uuid

        await self.projects.get_scoped(workspace_id, project_id)  # tenant check
        ext = os.path.splitext(getattr(file, "filename", "") or "")[1].lower() or ".mp4"
        if ext not in (".mp4", ".mov", ".webm", ".m4v", ".avi", ".mkv"):
            raise BadRequestError("Unsupported video format. Use mp4, mov, webm, m4v, avi or mkv.")
        uploads_dir = os.path.join(settings.storage_dir, "uploads")
        os.makedirs(uploads_dir, exist_ok=True)
        dest = os.path.join(uploads_dir, f"{uuid.uuid4().hex}{ext}")
        data = await file.read()
        if not data:
            raise BadRequestError("The uploaded file is empty.")
        with open(dest, "wb") as fh:
            fh.write(data)
        recipe = {
            "mode": "caption_upload",
            "source_video": dest,
            "language": opts.get("language", "ar"),
            "effects": [e for e in (opts.get("effects") or []) if e],
            "captions": {
                "enabled": True,
                "style": opts.get("style", "modern_dark"),
                "words_per_phrase": int(opts.get("words_per_phrase", 3)),
            },
        }
        return await self.jobs.add(
            VideoJob(workspace_id=workspace_id, project_id=project_id, status="pending", recipe=recipe)
        )

    async def list(self, workspace_id: str, project_id: str) -> List[VideoJob]:
        await self.projects.get_scoped(workspace_id, project_id)
        return await self.jobs.list_for_project(project_id)

    async def get_scoped(self, workspace_id: str, job_id: str) -> VideoJob:
        job = await self.jobs.get(job_id)
        if job is None:
            raise NotFoundError("Video job not found.")
        if job.workspace_id != workspace_id:
            raise ForbiddenError("This video job belongs to another workspace.")
        return job

    # ---------- background job ----------
    @staticmethod
    async def run_job(job_id: str) -> None:
        async with AsyncSessionLocal() as session:
            repo = VideoJobRepository(session)
            job = await repo.get(job_id)
            if job is None:
                return
            job.status = "running"
            job.stage = "Starting…"
            job.progress = 3
            await session.commit()
            try:
                if (job.recipe or {}).get("mode") == "caption_upload":
                    await VideoService._execute_caption_upload(session, repo, job)
                else:
                    await VideoService._execute(session, repo, job)
            except Exception as exc:  # noqa: BLE001
                logger.exception("Video job %s failed", job_id)
                await session.rollback()
                job = await repo.get(job_id)
                if job:
                    job.status = "failed"
                    job.stage = "Failed"
                    job.error = _friendly_error(exc)
                    await session.commit()

    @staticmethod
    async def _fetch_broll(voiceover_text: str, job_id: str, portrait: bool, on_step=None) -> list:
        """Ask the LLM for b-roll search terms, then download one Pexels clip each.

        Bounded on every axis so it can NEVER stall the render (the classic
        'audio done, video never comes' bug): at most 4 clips, short per-request
        timeouts, and `on_step(done, total)` fires so the progress bar keeps
        moving while clips download.
        """
        pexels = PexelsProvider()
        if not pexels.enabled:
            logger.info("Pexels not configured (PEXELS_API_KEY) — using colour background.")
            return []
        # 1) LLM → English scene queries (cap at 4 for speed)
        queries: list = []
        try:
            res = await get_llm_gateway().prompt(voiceover_text[:1500], system=_BROLL_SYSTEM, temperature=0.4)
            parsed = extract_json(res.text, default=[])
            queries = [str(q).strip() for q in parsed if str(q).strip()][:4]
        except Exception as exc:  # noqa: BLE001
            logger.warning("b-roll query generation failed: %s", exc)
        if not queries:
            queries = ["team working office", "happy people technology", "city lifestyle"]
        # 2) download one clip per query (video, photo fallback), bounded timeouts
        broll_dir = os.path.join(settings.storage_dir, "broll")
        os.makedirs(broll_dir, exist_ok=True)
        paths: list = []
        total = len(queries)
        for i, q in enumerate(queries):
            if on_step:
                await on_step(i, total)
            vid = await pexels.best_video(q, portrait=portrait, timeout=12)
            if vid:
                dest = os.path.join(broll_dir, f"{job_id}_{i}.mp4")
                if await pexels.download(vid["link"], dest, timeout=35):
                    paths.append(dest)
                    continue
            photo = await pexels.best_photo(q, portrait=portrait, timeout=12)
            if photo:
                dest = os.path.join(broll_dir, f"{job_id}_{i}.jpg")
                if await pexels.download(photo, dest, timeout=20):
                    paths.append(dest)
        logger.info("b-roll: %d clip(s) from %d query(ies)", len(paths), total)
        return paths

    @staticmethod
    async def _execute_caption_upload(session, repo: VideoJobRepository, job: VideoJob) -> None:
        """Uploaded-video flow: extract audio → Whisper transcribe → burn captions
        (+ optional effects) onto the ORIGINAL video, keeping its own voice."""
        recipe = job.recipe or {}
        source = recipe.get("source_video")
        if not source or not os.path.exists(source):
            raise BadRequestError("The uploaded video could not be found on the server.")
        audio_dir = os.path.join(settings.storage_dir, "audio")
        video_dir = os.path.join(settings.storage_dir, "videos")
        os.makedirs(audio_dir, exist_ok=True)
        os.makedirs(video_dir, exist_ok=True)
        composer = MoviePyComposer()

        # 1) pull the audio track out for transcription
        await VideoService._progress(session, job, "Extracting audio", 15)
        audio_path = os.path.join(audio_dir, f"upload_{job.id}.mp3")
        await asyncio.to_thread(composer.extract_audio, source, audio_path)
        job.audio_url = _media_url(audio_path)

        # 2) Whisper → word timings (the only caption source for uploaded footage)
        await VideoService._progress(session, job, "Transcribing speech", 35)
        words = await asyncio.to_thread(
            WhisperTranscriber().transcribe, audio_path, recipe.get("language", "ar")
        )
        words_data = [{"word": w.word, "start": w.start, "end": w.end} for w in words]
        job.transcript = words_data
        job.voiceover_text = " ".join(w["word"] for w in words_data)
        await VideoService._progress(session, job, "Adding captions & effects", 60)

        # 3) burn captions + effects onto the original video
        cap = recipe.get("captions", {}) or {}
        out_path = os.path.join(video_dir, f"captioned_{job.id}.mp4")
        holder = {"frac": 0.0}
        render = asyncio.create_task(asyncio.to_thread(
            composer.caption_video,
            source_path=source,
            words=words_data,
            output_path=out_path,
            caption_style=cap.get("style", "modern_dark"),
            words_per_phrase=cap.get("words_per_phrase", 3),
            effects=recipe.get("effects", []),
            on_progress=lambda fr: holder.update(frac=fr),
        ))
        while not render.done():
            await asyncio.sleep(1.5)
            await VideoService._progress(session, job, "Rendering", min(97, 60 + round(37 * holder["frac"])))
        await render  # surface any render exception

        job.outputs = [{"format": "captioned", "url": _media_url(out_path), "path": out_path}]
        job.status = "completed"
        job.stage = "Done"
        job.progress = 100
        await session.commit()
        logger.info("Caption-upload job %s completed", job.id)

    @staticmethod
    async def _progress(session, job: VideoJob, stage: str, pct: int) -> None:
        """Persist the current step + percent so the UI's poll can render a bar."""
        job.stage = stage
        job.progress = max(0, min(100, pct))
        await session.commit()

    @staticmethod
    async def _execute(session, repo: VideoJobRepository, job: VideoJob) -> None:
        recipe = job.recipe or {}
        audio_dir = os.path.join(settings.storage_dir, "audio")
        video_dir = os.path.join(settings.storage_dir, "videos")
        os.makedirs(audio_dir, exist_ok=True)
        os.makedirs(video_dir, exist_ok=True)

        # 1) clean script (LLM) or use as-is. A transient LLM hiccup must NOT kill
        # the render — fall back to the raw script.
        script = recipe.get("script", "")
        voiceover_text = script
        voice_id = recipe.get("voice_id", "ar-EG-ShakirNeural")
        if recipe.get("clean_script", True):
            await VideoService._progress(session, job, "Cleaning script", 10)
            # Egyptian voices → rewrite the spoken text into natural Egyptian
            # colloquial so the neural voice sounds 100% Egyptian (not formal).
            is_egyptian = str(voice_id).startswith("ar-EG")
            clean_prompt = _EGYPTIAN_SYSTEM if is_egyptian else _CLEAN_SYSTEM
            try:
                result = await get_llm_gateway().prompt(
                    script, system=clean_prompt, temperature=0.4 if is_egyptian else 0.2
                )
                cleaned = result.text.strip()
                if cleaned:
                    voiceover_text = cleaned
            except Exception as exc:  # noqa: BLE001
                logger.warning("script cleanup failed (%s); using raw script", exc)
        job.voiceover_text = voiceover_text
        await VideoService._progress(session, job, "Script ready", 20)

        # 2) TTS
        await VideoService._progress(session, job, "Generating voiceover", 30)
        audio_path = os.path.join(audio_dir, f"voiceover_{job.id}.mp3")
        synthesizer = resolve_synthesizer(voice_id)
        await synthesizer.synthesize(voiceover_text, audio_path, voice_id)
        job.audio_url = _media_url(audio_path)
        await VideoService._progress(session, job, "Voiceover ready", 45)

        # 3) caption word-timings. Prefer edge-tts's exact WordBoundary events —
        # they carry the REAL script words + precise timing. Whisper (a guess,
        # weak on Arabic) is only the fallback for non-edge voices.
        await VideoService._progress(session, job, "Preparing captions", 55)
        edge_timings = getattr(synthesizer, "last_timings", None)
        if edge_timings:
            words = edge_timings  # exact script words + timing from edge-tts
        else:
            words = WhisperTranscriber().transcribe(audio_path, language=recipe.get("language", "ar"))
        words_data = [{"word": w.word, "start": w.start, "end": w.end} for w in words]
        job.transcript = words_data
        await VideoService._progress(session, job, "Captions ready", 58)

        # 3b) fetch real b-roll (Pexels) so the video shows relevant footage, not a
        # flat colour. Portrait footage for vertical formats. Best-effort: any
        # failure just falls back to the colour background.
        await VideoService._progress(session, job, "Finding visuals", 60)
        want_portrait = any(fmt.resolve(f)[1] >= fmt.resolve(f)[0] for f in recipe.get("formats", ["9:16"]))

        async def _broll_step(done: int, total: int) -> None:
            # move the bar 60→65 as clips download so it never looks frozen
            pct = 60 + round(5 * done / max(1, total))
            await VideoService._progress(session, job, f"Finding visuals ({done}/{total})", pct)

        # Hard overall budget: even if Pexels is slow, the video must render.
        try:
            bg_clips = await asyncio.wait_for(
                VideoService._fetch_broll(voiceover_text, job.id, want_portrait, _broll_step),
                timeout=90,
            )
        except asyncio.TimeoutError:
            logger.warning("b-roll fetch exceeded 90s budget — rendering on colour background")
            bg_clips = []

        # 4) render each format — spread 65→95% evenly across the requested formats
        cap = recipe.get("captions", {}) or {}
        composer = MoviePyComposer()
        outputs = []
        bg_color = tuple(recipe.get("background_color") or (15, 23, 42))
        format_list = recipe.get("formats", ["9:16"])
        for idx, f in enumerate(format_list):
            # Each format owns a 30%-wide band of the bar; the render callback moves
            # the bar *within* that band so it never looks frozen during the encode.
            base = 65 + round(30 * idx / max(1, len(format_list)))
            span = round(30 / max(1, len(format_list)))
            await VideoService._progress(session, job, f"Rendering {f}", base)
            size = fmt.resolve(f)
            out_path = os.path.join(video_dir, f"video_{job.id}_{f.replace(':', 'x')}.mp4")

            holder = {"frac": 0.0}
            render = asyncio.create_task(asyncio.to_thread(
                composer.render,
                audio_path=audio_path,
                words=words_data,
                output_path=out_path,
                size=size,
                fps=recipe.get("fps", 20),
                words_per_phrase=cap.get("words_per_phrase", 3),
                caption_style=cap.get("style", "modern_dark"),
                captions_enabled=cap.get("enabled", True),
                background_clips=bg_clips or None,
                background_color=bg_color,
                on_progress=lambda fr: holder.update(frac=fr),
            ))
            shown = base
            while not render.done():
                await asyncio.sleep(1.5)
                # monotonic: never let the bar jump backwards during the encode
                target = min(base + span - 1, base + round(span * holder["frac"]))
                if target > shown:
                    shown = target
                    await VideoService._progress(session, job, f"Rendering {f}", shown)
            await render  # surface any render exception
            outputs.append({"format": f, "url": _media_url(out_path), "path": out_path})

        job.outputs = outputs
        job.status = "completed"
        job.stage = "Done"
        job.progress = 100
        await session.commit()
        logger.info("Video job %s completed: %d format(s)", job.id, len(outputs))


def _friendly_error(exc: Exception) -> str:
    """Turn low-level failures into something a user can act on."""
    msg = str(exc)
    # Python 3.9.0 has a broken typing module that crashes aiohttp/moviepy on
    # import (TypeError: unhashable type: 'list'). Same root cause as the /docs
    # crash. The only real fix is a newer Python.
    if "unhashable type" in msg or ("typing" in msg and "hash" in msg):
        return (
            "The voiceover/render engine couldn't load on this Python build "
            "(3.9.0 has a known typing bug). Upgrade the backend to Python 3.10+ "
            "to enable video generation. Everything else works on 3.9."
        )
    if isinstance(exc, ModuleNotFoundError) or "No module named" in msg:
        return (
            "Video dependencies aren't installed. Run: "
            "pip install -r requirements-media.txt (Python 3.10+)."
        )
    return msg[:1000]


def _media_url(path: str) -> str:
    """Map a storage path to its served /media URL."""
    rel = os.path.relpath(path, settings.storage_dir).replace(os.sep, "/")
    return f"/media/{rel}"
