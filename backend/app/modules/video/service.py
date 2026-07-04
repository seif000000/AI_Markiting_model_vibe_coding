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

import os
from typing import List, Optional

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.core.errors import BadRequestError, ForbiddenError, NotFoundError
from app.core.logging import get_logger
from app.infrastructure.models.video import VideoJob
from app.infrastructure.repositories.video_repo import VideoJobRepository
from app.modules.projects.service import ProjectService
from app.modules.video import formats as fmt
from app.providers.llm.gateway import get_llm_gateway
from app.providers.speech.synthesizer import resolve_synthesizer
from app.providers.speech.whisper_asr import WhisperTranscriber
from app.providers.video.composer import MoviePyComposer

logger = get_logger(__name__)

_CLEAN_SYSTEM = (
    "You extract ONLY the spoken voiceover text from a video script. Keep the "
    "original spoken words verbatim (including dialect/colloquial forms — do NOT "
    "translate or formalize). Remove all visual cues, camera/SFX directions, "
    "labels (Hook/CTA), timestamps and actor names. Output one flowing paragraph, "
    "nothing else."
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
            await session.commit()
            try:
                await VideoService._execute(session, repo, job)
            except Exception as exc:  # noqa: BLE001
                logger.exception("Video job %s failed", job_id)
                await session.rollback()
                job = await repo.get(job_id)
                if job:
                    job.status = "failed"
                    job.error = str(exc)[:1000]
                    await session.commit()

    @staticmethod
    async def _execute(session, repo: VideoJobRepository, job: VideoJob) -> None:
        recipe = job.recipe or {}
        audio_dir = os.path.join(settings.storage_dir, "audio")
        video_dir = os.path.join(settings.storage_dir, "videos")
        os.makedirs(audio_dir, exist_ok=True)
        os.makedirs(video_dir, exist_ok=True)

        # 1) clean script (LLM) or use as-is
        script = recipe.get("script", "")
        if recipe.get("clean_script", True):
            result = await get_llm_gateway().prompt(script, system=_CLEAN_SYSTEM, temperature=0.2)
            voiceover_text = result.text.strip()
        else:
            voiceover_text = script
        job.voiceover_text = voiceover_text
        await session.commit()

        # 2) TTS
        voice_id = recipe.get("voice_id", "ar-EG-ShakirNeural")
        audio_path = os.path.join(audio_dir, f"voiceover_{job.id}.mp3")
        synthesizer = resolve_synthesizer(voice_id)
        await synthesizer.synthesize(voiceover_text, audio_path, voice_id)
        job.audio_url = _media_url(audio_path)
        await session.commit()

        # 3) transcribe (word timestamps)
        transcriber = WhisperTranscriber()
        words = transcriber.transcribe(audio_path, language=recipe.get("language", "ar"))
        words_data = [{"word": w.word, "start": w.start, "end": w.end} for w in words]
        job.transcript = words_data
        await session.commit()

        # 4) render each format
        cap = recipe.get("captions", {}) or {}
        composer = MoviePyComposer()
        outputs = []
        bg_color = tuple(recipe.get("background_color") or (15, 23, 42))
        for f in recipe.get("formats", ["9:16"]):
            size = fmt.resolve(f)
            out_path = os.path.join(video_dir, f"video_{job.id}_{f.replace(':', 'x')}.mp4")
            composer.render(
                audio_path=audio_path,
                words=words_data,
                output_path=out_path,
                size=size,
                fps=recipe.get("fps", 20),
                words_per_phrase=cap.get("words_per_phrase", 3),
                caption_style=cap.get("style", "modern_dark"),
                captions_enabled=cap.get("enabled", True),
                background_color=bg_color,
            )
            outputs.append({"format": f, "url": _media_url(out_path), "path": out_path})

        job.outputs = outputs
        job.status = "completed"
        await session.commit()
        logger.info("Video job %s completed: %d format(s)", job.id, len(outputs))


def _media_url(path: str) -> str:
    """Map a storage path to its served /media URL."""
    rel = os.path.relpath(path, settings.storage_dir).replace(os.sep, "/")
    return f"/media/{rel}"
