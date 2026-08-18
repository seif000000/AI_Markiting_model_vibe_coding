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
from typing import Dict, List, Optional

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.core.errors import BadRequestError, ForbiddenError, NotFoundError
from app.core.json_utils import extract_json
from app.core.logging import get_logger
from app.domain.ports.media import WordTiming
from app.infrastructure.models.video import VideoJob, VideoSource
from app.infrastructure.repositories.video_repo import VideoJobRepository
from app.infrastructure.repositories.video_source_repo import VideoSourceRepository
from app.modules.video.captioning import segment_captions
from app.modules.video.plan_compiler import _ffmpeg_cut_concat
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


def _attach_captions(job: VideoJob) -> None:
    """Populate a transient `captions` attr (editable phrase lines) for the API:
    the user's edited lines if present, else auto-segmented from the transcript."""
    rec = job.recipe or {}
    edited = rec.get("edited_captions")
    if edited:
        job.captions = [
            {"text": p.get("text", ""), "start": p.get("start", 0.0), "end": p.get("end", 0.0)}
            for p in edited
        ]
        return
    tr = job.transcript or []
    if tr:
        wt = [WordTiming(w["word"], w["start"], w["end"]) for w in tr]
        job.captions = [
            {"text": p["text"], "start": p["start"], "end": p["end"]}
            for p in segment_captions(wt)
        ]
    else:
        job.captions = None


class VideoService:
    def __init__(self, session: AsyncSession):
        self.session = session
        self.jobs = VideoJobRepository(session)
        self.sources = VideoSourceRepository(session)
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

    @staticmethod
    async def _save_video_file(file) -> str:
        """Validate + persist an uploaded video to storage/uploads, returning its
        on-disk path. Shared by submit_upload (single-render legacy path) and
        submit_source (Task 10 understand-once pipeline) so both reject the same
        formats and land the bytes the same way."""
        import uuid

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
        return dest

    async def submit_upload(self, workspace_id: str, project_id: str, file, opts: dict) -> VideoJob:
        """Save an uploaded video and queue a caption+effects job for it."""
        await self.projects.get_scoped(workspace_id, project_id)  # tenant check
        dest = await VideoService._save_video_file(file)
        # Auto-Montage = the one-click "make it professional like the reference reel":
        # it turns on the full editor stack automatically — cut silences, punch-in
        # zoom, bold yellow captions, big keyword pops, auto SFX and a music bed — so
        # the user just uploads and gets a finished montage with zero tweaking.
        auto = bool(opts.get("auto_montage"))
        effects = [e for e in (opts.get("effects") or []) if e]
        if auto and "smart" not in effects:
            effects.append("smart")            # emphasis punch-in zoom
        style = opts.get("style") or ""
        if not style or (auto and style == "modern_dark"):
            style = "bold_yellow" if auto else (style or "modern_dark")
        recipe = {
            "mode": "caption_upload",
            "source_video": dest,
            "language": opts.get("language", "ar"),
            "auto_montage": auto,
            # AI Director: plan a full creative cut from a one-line goal (auto-montage only).
            "director": bool(opts.get("director")) and auto,
            "goal": opts.get("goal", ""),
            "length_hint": opts.get("length_hint"),
            "music": bool(opts.get("music", auto)),   # music on by default in auto mode
            "effects": effects,
            # Auto-montage fills the 9:16 frame with the speaker (base punch-in) — a
            # zoomed-out talking head with dead space is the #1 "not professional" tell.
            "punch_in": 1.5 if auto else 1.0,
            "grade": auto,   # cinematic colour pop (contrast/saturation/vignette) in auto-montage
            "broll": auto,   # cut relevant stock footage over the speaker (external footage)
            "reframe": bool(opts.get("reframe")),
            "orientation": opts.get("orientation", "auto"),
            "quality": opts.get("quality", "high"),
            "trim_silence": bool(opts.get("trim_silence")) or auto,
            "captions": {
                "enabled": True,
                "style": style,
                "words_per_phrase": int(opts.get("words_per_phrase", 3)),
            },
        }
        return await self.jobs.add(
            VideoJob(workspace_id=workspace_id, project_id=project_id, status="pending", recipe=recipe)
        )

    # ---- Task 10: understand once → plan a full montage + several reels ------
    async def submit_source(self, workspace_id: str, project_id: str, file, opts: dict) -> VideoSource:
        """Save an uploaded video as a `VideoSource` — the ONE-cached-understanding
        entry point. Unlike `submit_upload` this queues NO render: the caller schedules
        `run_source` in the background, which understands the clip once and PLANS every
        output (never renders one) — the user picks which to actually render via
        `submit_render`. `goal`/`language`/base render params are stashed under
        `understanding.params` so `run_source` (and later the timeline compiler) can
        read them back before the real `understanding` artifact overwrites this
        placeholder."""
        await self.projects.get_scoped(workspace_id, project_id)  # tenant check
        dest = await VideoService._save_video_file(file)
        params = {
            "quality": opts.get("quality", "high"),
            "punch_in": float(opts.get("punch_in", 1.5)),
            "grade": bool(opts.get("grade", True)),
            "effects": [str(e) for e in (opts.get("effects") or ["smart"]) if str(e).strip()],
            "reframe": bool(opts.get("reframe")),
            "orientation": opts.get("orientation", "auto"),
        }
        source = VideoSource(
            workspace_id=workspace_id, project_id=project_id, path=dest,
            duration=0.0, language=opts.get("language", "ar"), goal=opts.get("goal", ""),
            status="pending", stage="في الانتظار", progress=0,
            understanding={"params": params},
        )
        return await self.sources.add(source)

    async def get_source(self, workspace_id: str, source_id: str) -> VideoSource:
        """Tenant-checked single-source fetch, e.g. for `GET /sources/{id}`."""
        source = await self.sources.get(source_id)
        if source is None:
            raise NotFoundError("Video source not found.")
        if source.workspace_id != workspace_id:
            raise ForbiddenError("This video source belongs to another workspace.")
        return source

    async def list_outputs(self, workspace_id: str, source_id: str) -> List[VideoJob]:
        """Every planned/rendered output for one source, tenant-checked, full montage
        first then reels (`_order_outputs`)."""
        from sqlalchemy import select

        source = await self.get_source(workspace_id, source_id)
        result = await self.session.execute(select(VideoJob).where(VideoJob.source_id == source.id))
        jobs = list(result.scalars().all())
        return VideoService._order_outputs(jobs)

    @staticmethod
    def _order_outputs(jobs: List[VideoJob]) -> List[VideoJob]:
        """The full montage always leads the grid; reels follow in creation order."""
        return sorted(jobs, key=lambda j: (j.kind != "full", j.created_at))

    async def submit_render(self, workspace_id: str, project_id: str, job_id: str) -> VideoJob:
        """Move a `planned` output onto the existing render path. Idempotent-safe:
        anything not `planned` is rejected rather than silently re-rendered."""
        job = await self.get_scoped(workspace_id, job_id)
        if job.status != "planned":
            raise BadRequestError("This output is not waiting to be rendered.")
        job.status = "pending"
        job.stage = "Queued"
        job.progress = 0
        job.error = None
        return job

    async def list(self, workspace_id: str, project_id: str) -> List[VideoJob]:
        await self.projects.get_scoped(workspace_id, project_id)
        jobs = await self.jobs.list_for_project(project_id)
        for j in jobs:
            _attach_captions(j)
        return jobs

    async def get_scoped(self, workspace_id: str, job_id: str) -> VideoJob:
        job = await self.jobs.get(job_id)
        if job is None:
            raise NotFoundError("Video job not found.")
        if job.workspace_id != workspace_id:
            raise ForbiddenError("This video job belongs to another workspace.")
        _attach_captions(job)
        return job

    async def submit_recaption(
        self, workspace_id: str, project_id: str, source_job_id: str, captions: list,
        sfx: Optional[list] = None, overlays: Optional[list] = None,
        effects: Optional[list] = None,
    ) -> VideoJob:
        """Re-render a caption-upload job with the user's edited caption lines
        (fixed words / added emoji), placed sound effects and image overlays. Reuses
        the original uploaded video."""
        src = await self.get_scoped(workspace_id, source_job_id)
        rec = src.recipe or {}
        # If the first pass cut silences, everything downstream (and the user's edited
        # timings) is on the TRIMMED timeline — reuse that file so re-render stays synced.
        source_video = rec.get("trimmed_source") or rec.get("source_video")
        if not source_video or not os.path.exists(source_video):
            raise BadRequestError("The original video is no longer available to re-caption.")
        clean = [
            {"text": str(c.get("text", "")).strip(),
             "start": float(c.get("start", 0.0)), "end": float(c.get("end", 0.0))}
            for c in captions if str(c.get("text", "")).strip()
        ]
        if not clean:
            raise BadRequestError("No caption lines to render.")
        clean_sfx = [
            {"file": str(s.get("file", "")), "start": max(0.0, float(s.get("start", 0.0))),
             "volume": float(s.get("volume", 1.0))}
            for s in (sfx or []) if str(s.get("file", "")).strip()
        ]
        clean_overlays = [
            {"file": str(o.get("file", "")),
             "start": max(0.0, float(o.get("start", 0.0))),
             "end": max(0.0, float(o.get("end", 0.0))),
             "x": float(o.get("x", 0.5)), "y": float(o.get("y", 0.28)),
             "width": float(o.get("width", 0.32)), "scale": float(o.get("scale", 1.0)),
             "anim": str(o.get("anim", "pop")), "opacity": float(o.get("opacity", 1.0)),
             "rotate": float(o.get("rotate", 0.0))}
            for o in (overlays or []) if str(o.get("file", "")).strip()
        ]
        # Effects: the AI Director (or the UI) can override the effect set on re-render
        # (e.g. apply its smart_zoom); otherwise keep whatever was chosen at upload.
        clean_effects = (
            [str(e).strip() for e in effects if str(e).strip()]
            if effects is not None else rec.get("effects", [])
        )
        recipe = {
            "mode": "caption_upload",
            "source_video": source_video,
            "language": rec.get("language", "ar"),
            "effects": clean_effects,
            "reframe": bool(rec.get("reframe")),
            "orientation": rec.get("orientation", "auto"),
            "quality": rec.get("quality", "high"),
            "captions": rec.get("captions", {"enabled": True, "style": "modern_dark"}),
            "edited_captions": clean,
            "sfx_cues": clean_sfx,
            "overlay_cues": clean_overlays,
        }
        return await self.jobs.add(
            VideoJob(workspace_id=workspace_id, project_id=project_id, status="pending", recipe=recipe)
        )

    async def submit_timeline_render(
        self, workspace_id: str, project_id: str, source_job_id: str, timeline: dict,
    ) -> VideoJob:
        """Render the final video from an EDITED timeline (the human editor's version).
        The timeline is the single source of truth: every element the engine placed is in
        it, so re-rendering applies the user's changes WITHOUT losing anything (framing,
        grade, music, b-roll, FX all survive — unlike the caption-only re-render path)."""
        from app.modules.video import timeline as tl_lib

        src = await self.get_scoped(workspace_id, source_job_id)  # tenant check
        rec = src.recipe or {}
        norm = tl_lib.normalize(timeline or {})
        base = norm.get("base") or {}
        # backfill the source clip from the original job if the client omitted it
        if not base.get("source_video"):
            base["source_video"] = (
                ((rec.get("timeline") or {}).get("base") or {}).get("source_video")
                or rec.get("trimmed_source") or rec.get("source_video"))
            norm["base"] = base
        sv = base.get("source_video")
        if not sv or not os.path.exists(sv):
            raise BadRequestError("The source video for this timeline is no longer available.")
        recipe = {"mode": "timeline_render", "timeline": norm,
                  "language": rec.get("language", "ar")}
        return await self.jobs.add(
            VideoJob(workspace_id=workspace_id, project_id=project_id, status="pending", recipe=recipe)
        )

    async def approve_plan(
        self, workspace_id: str, project_id: str, job_id: str, *,
        length_hint: Optional[int] = None, regenerate: bool = False,
    ) -> VideoJob:
        """Approve the AI Director's proposal (→ render the cut). The job must already
        be `awaiting_plan_approval`. Mutates the SAME job (the caller commits + re-runs
        it).

        Approving compiles the plan into a timeline (cut → remap → timeline recipe) —
        pure data, no encoding — and hands off to the single `timeline_render` render
        path; the actual cut is materialised (and cached) later, when the render job
        runs `VideoService._prepare_source`.

        `regenerate` (propose a fresh single plan) is retired as of Task 10: the
        `VideoSource` pipeline (`run_source`) now plans EVERY output — a full montage
        plus several reels — up front, and `submit_render` lets the user pick which of
        those to actually render. There is no more single mutable plan to regenerate,
        so a caller still passing `regenerate=True` gets a clear error instead of being
        silently routed to a `director_replan` mode this service no longer executes."""
        job = await self.get_scoped(workspace_id, job_id)  # tenant check
        recipe = dict(job.recipe or {})
        if not recipe.get("plan"):
            raise BadRequestError("This job has no AI Director plan to approve.")
        if regenerate:
            raise BadRequestError(
                "إعادة اقتراح خطة واحدة اتلغت. ارفع الفيديو من جديد عشان تاخد شبكة كاملة "
                "من المخرجات (مونتاج كامل + ريلز) تختار منها اللي يعجبك."
            )
        if length_hint is not None:
            recipe["length_hint"] = length_hint
        recipe = VideoService._compile_approved_plan(recipe, job_id)
        job.recipe = recipe
        job.status = "pending"
        job.stage = "Queued"
        job.progress = 5
        return job

    @staticmethod
    def _compile_approved_plan(recipe: dict, job_id: str) -> dict:
        """Compile an approved Director plan into a timeline (data only — no encoding,
        so this is cheap enough to run inline in the `approve-plan` request). Returns
        the recipe to persist.

        The router commits and only THEN schedules `run_job` in the background, so on a
        CompileError (e.g. the LLM's plan references segment_ids that don't exist in the
        content map — `ordered_segments` returns [] — a real failure mode, not
        theoretical) we don't need to run the fallback montage inline here: we just point
        the recipe back at the ORIGINAL rule-based `caption_upload` path, exactly like
        the pre-refactor `_execute_director_render` did, and the background job produces
        it. The render must never be lost to a bad plan — only a data-integrity problem
        (the plan's own source video or content map is gone) is worth failing outright,
        since there is nothing left to fall back to."""
        from app.modules.video import plan_compiler

        recipe = dict(recipe)
        cm = recipe.get("content_map")
        source = recipe.get("source_video")
        if not (cm and source and os.path.exists(source)):
            raise BadRequestError("The Director plan's source video is no longer available.")
        gfx_dir = os.path.join(settings.storage_dir, "director", str(job_id))
        try:
            compiled = plan_compiler.compile_plan(
                recipe["plan"], cm, source, recipe.get("words_data") or [],
                base={"quality": recipe.get("quality", "high"),
                      "punch_in": recipe.get("punch_in", 1.5),
                      "grade": bool(recipe.get("grade", True)),
                      "effects": list(recipe.get("effects") or ["smart"]),
                      "reframe": bool(recipe.get("reframe")),
                      "orientation": recipe.get("orientation", "auto")},
                out_dir=gfx_dir)
        except plan_compiler.CompileError as exc:
            logger.warning(
                "director plan failed to compile (%s); falling back to the rule-based montage", exc)
            recipe.update(mode="caption_upload", director=False, plan_approved=False)
            return recipe
        recipe["timeline"] = compiled["timeline"]
        recipe["mode"] = "timeline_render"
        recipe["plan_approved"] = True
        return recipe

    async def autodirect(self, workspace_id: str, job_id: str) -> dict:
        """Ask the AI Director (LLM) to auto-plan sticker overlays + effects for a
        captioned job, returning suggestions for the user to tweak on the timeline.
        Never renders — the user reviews, then re-renders."""
        from app.modules.video import director
        job = await self.get_scoped(workspace_id, job_id)  # attaches job.captions
        caps = job.captions or []
        duration = max((float(c.get("end", 0.0)) for c in caps), default=0.0) + 1.0
        return await director.autodirect(caps, duration)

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
                mode = (job.recipe or {}).get("mode")
                if mode == "caption_upload":
                    await VideoService._execute_caption_upload(session, repo, job)
                elif mode == "timeline_render":
                    await VideoService._execute_timeline_render(session, repo, job)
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

    # ---------- background job: understand once → plan every output (Task 10) --
    @staticmethod
    async def run_source(source_id: str) -> None:
        """The `VideoSource` pipeline: probe → transcribe → `build_understanding` →
        plan a full montage + up to `max_reels_for(duration)` reels → insert one
        `planned` VideoJob per output. Renders NOTHING — `submit_render` flips a
        chosen output to `pending` and the existing `run_job` renders it. Mirrors
        `run_job`'s shape exactly: its own session, `_source_progress`-style
        stage/percent commits, and the whole body wrapped so any failure leaves the
        source `failed` with a friendly error rather than stuck `running` forever."""
        async with AsyncSessionLocal() as session:
            sources = VideoSourceRepository(session)
            jobs = VideoJobRepository(session)
            source = await sources.get(source_id)
            if source is None:
                return
            source.status = "running"
            source.stage = "بنجهز الفيديو"
            source.progress = 3
            await session.commit()
            try:
                await VideoService._run_source_pipeline(session, sources, jobs, source)
            except Exception as exc:  # noqa: BLE001
                logger.exception("Video source %s failed", source_id)
                await session.rollback()
                source = await sources.get(source_id)
                if source:
                    source.status = "failed"
                    source.stage = "معلش، حصلت مشكلة"
                    source.error = _friendly_error(exc)
                    await session.commit()

    @staticmethod
    async def _source_progress(session, source: VideoSource, stage: str, pct: int) -> None:
        """Persist the current step + percent so the UI's poll can render a bar,
        exactly like `_progress` does for a `VideoJob`."""
        source.stage = stage
        source.progress = max(0, min(100, pct))
        await session.commit()

    @staticmethod
    async def _run_source_pipeline(
        session, sources: VideoSourceRepository, jobs: VideoJobRepository, source: VideoSource,
    ) -> None:
        from app.modules.video import plan_compiler
        from app.modules.video import reels as reels_lib
        from app.modules.video import understanding as understanding_lib

        source_path = source.path
        if not source_path or not os.path.exists(source_path):
            raise BadRequestError("The uploaded video could not be found on the server.")
        params = (source.understanding or {}).get("params") or {}
        language = source.language or "ar"
        audio_dir = os.path.join(settings.storage_dir, "audio")
        os.makedirs(audio_dir, exist_ok=True)
        composer = MoviePyComposer()

        # 1) probe duration — the one step that must succeed; nothing downstream can
        # plan anything without it.
        await VideoService._source_progress(session, source, "بنقيس مدة الفيديو", 6)
        duration, _w, _h, _fps = await asyncio.to_thread(composer._probe_video, source_path)
        source.duration = float(duration)
        await session.commit()

        # 2) extract audio, then Whisper-transcribe it. Both are best-effort — a clip
        # with no clear speech (or a failed extraction) still gets an understanding
        # artifact (silent/music-only clips are a real, supported case, not a failure).
        #
        # GPU budget note (RTX 3070, 8 GB, models run sequentially): WhisperTranscriber
        # should be unloaded here before build_understanding loads the vision captioner.
        # It has NO unload path — its model lives in a process-wide `_MODEL_CACHE` dict
        # keyed by (backend, size, device, compute) with no eviction method, unlike
        # FlorenceCaptioner.unload(). We do not invent one; see the Task 10 report.
        await VideoService._source_progress(session, source, "بنسمع الكلام", 15)
        audio_path = os.path.join(audio_dir, f"source_{source.id}.mp3")
        try:
            await asyncio.to_thread(composer.extract_audio, source_path, audio_path)
        except Exception as exc:  # noqa: BLE001
            logger.warning("source %s: audio extraction failed (%s); transcribing the source file directly",
                            source.id, exc)
            audio_path = source_path
        words_data: list = []
        try:
            words = await asyncio.to_thread(WhisperTranscriber().transcribe, audio_path, language)
            words_data = [{"word": w.word, "start": w.start, "end": w.end} for w in words]
        except Exception as exc:  # noqa: BLE001
            logger.warning("source %s: transcription failed (%s); understanding continues without speech",
                            source.id, exc)

        # 3) build_understanding — the ONE cached artifact everything downstream reads
        # (Tasks 5-6). Its own on_progress reports 0-100 over its five layers; remap
        # that onto this pipeline's 20-70 band so the bar keeps moving smoothly.
        async def _tick(stage: str, pct: int) -> None:
            await VideoService._source_progress(session, source, stage, 20 + round(0.5 * pct))

        understanding = await understanding_lib.build_understanding(
            source_path, duration, words_data, language=language, audio_path=audio_path,
            on_progress=_tick,
        )
        # Keep the params submit_source stashed (m1): build_understanding's return has
        # no `params` key of its own, so without this a retry that re-reads
        # `source.understanding.get("params")` would silently fall back to defaults.
        understanding["params"] = params
        source.understanding = understanding
        await session.commit()

        # 4) how many reels this clip is worth, then let the LLM (or its deterministic
        # fallback) rank/decorate the candidate windows into finished reel plans.
        await VideoService._source_progress(session, source, "بنشوف نطلع منه كام ريل", 75)
        max_reels = reels_lib.max_reels_for(duration)
        reel_plans: list = []
        if max_reels > 0:
            try:
                reel_plans = await reels_lib.plan_reels(understanding, source.goal or "", max_reels, timeout=30.0)
            except Exception as exc:  # noqa: BLE001 — plan_reels itself never raises; stay defensive anyway
                logger.warning("source %s: plan_reels failed (%s)", source.id, exc)
                reel_plans = []

        # 5) the full montage — EVERYTHING kept, silences cut as gaps in the video
        # track (never a physically-trimmed file, so the human editor can restore
        # them). This must never fail to produce a job: even an understanding with
        # zero surviving layers still yields the untouched full-length clip.
        await VideoService._source_progress(session, source, "بنجهز المونتاج الكامل", 85)
        base_params = {
            "quality": params.get("quality", "high"),
            "punch_in": float(params.get("punch_in", 1.5)),
            "grade": bool(params.get("grade", True)),
            "effects": list(params.get("effects") or ["smart"]),
            "reframe": bool(params.get("reframe")),
            "orientation": params.get("orientation", "auto"),
        }
        full_timeline = VideoService._build_full_timeline(understanding, source_path, base_params)
        new_jobs: List[VideoJob] = [VideoJob(
            workspace_id=source.workspace_id, project_id=source.project_id, source_id=source.id,
            status="planned", stage="جاهز للرندر", progress=0, kind="full",
            title="المونتاج الكامل", hook_text=None,
            plan_reason="النسخة الكاملة من الفيديو، بس السكوتات اتقصت",
            recipe={"mode": "timeline_render", "timeline": full_timeline, "language": language},
        )]

        # 6) one timeline per reel plan, compiled via the SAME plan_compiler the AI
        # Director uses (Task 4) — a bad plan only drops that ONE reel, it never costs
        # the user the full montage or the other reels. Catches ANY exception (I2), not
        # just CompileError: compile_plan/_chips/build_timeline can raise other things
        # on a sufficiently malformed plan (e.g. a KeyError/TypeError deep in _chips),
        # and letting one of those escape to run_source's outer handler would fail the
        # WHOLE source — discarding the full montage that already rendered successfully
        # — instead of just dropping the one bad reel.
        if reel_plans:
            await VideoService._source_progress(session, source, "بنقص الريلز", 92)
            content_map = {"duration": duration, "language": language,
                           "segments": (understanding.get("speech") or {}).get("segments") or []}
            words = (understanding.get("speech") or {}).get("words") or []
            for i, plan in enumerate(reel_plans):
                gfx_dir = os.path.join(settings.storage_dir, "director", str(source.id), f"reel_{i}")
                try:
                    # The reel gets the SAME rule-based polish the full montage ships
                    # with — SFX, keyword pops, semantic + emotion emoji, motion FX,
                    # music bed — planned against the source and remapped onto THIS
                    # reel's cut (`ordered` carries the same src/out offsets
                    # `_offset_clips` produces, so the remap rule is identical).
                    # Without this a reel was a bare cut + captions: silent and flat.
                    ordered = plan_compiler.ordered_segments(plan, content_map)
                    reel_montage = (
                        VideoService._plan_full_montage(understanding, ordered) if ordered else None)
                    compiled = plan_compiler.compile_plan(
                        plan, content_map, source_path, words, base=dict(base_params),
                        out_dir=gfx_dir, montage=reel_montage)
                except Exception as exc:  # noqa: BLE001 — isolate this ONE reel's failure
                    logger.warning("source %s: reel %d failed to compile (%s)", source.id, i, exc)
                    continue
                new_jobs.append(VideoJob(
                    workspace_id=source.workspace_id, project_id=source.project_id, source_id=source.id,
                    status="planned", stage="جاهز للرندر", progress=0, kind="reel",
                    title=plan.get("title") or f"ريل {i + 1}",
                    hook_text=(plan.get("hook") or {}).get("text") or None,
                    plan_reason=plan.get("why") or None,
                    recipe={"mode": "timeline_render", "timeline": compiled["timeline"], "language": language},
                ))

        for j in new_jobs:
            session.add(j)
        source.status = "ready"
        source.stage = "خلصنا! المخرجات جاهزة تتراجع"
        source.progress = 100
        await session.commit()
        logger.info("source %s: %d output(s) planned (%d reel plan(s) proposed, %d compiled)",
                    source.id, len(new_jobs), len(reel_plans), len(new_jobs) - 1)

    @staticmethod
    def _keep_clips_from_silences(source_path: str, duration: float, silences: list) -> list:
        """The video-track clips for the full montage: the COMPLEMENT of the dead-air
        gaps `understanding.audio.silences` records — i.e. the same windows
        `silence.trim_silence` used to bake into a physically-cut file. Now they are
        gaps between video-track clips instead: nothing is re-encoded here, and the
        human editor can always drag a clip back out to restore a "removed" silence.
        No silences (or a non-positive duration) → the untouched whole-file clip, so
        the full montage is never missing its video track."""
        duration = float(duration or 0.0)
        if duration <= 0 or not source_path:
            return []
        gaps = sorted(
            (
                (max(0.0, float(s.get("start", 0.0))), min(duration, float(s.get("end", 0.0))))
                for s in (silences or [])
                if float(s.get("end", 0.0)) > float(s.get("start", 0.0))
            ),
            key=lambda g: g[0],
        )
        clips: List[dict] = []
        cur = 0.0
        for s, e in gaps:
            if s > cur + 0.05:
                clips.append({"src": source_path, "src_start": round(cur, 3), "src_end": round(s, 3)})
            cur = max(cur, e)
        if cur < duration - 0.05:
            clips.append({"src": source_path, "src_start": round(cur, 3), "src_end": round(duration, 3)})
        if not clips:
            clips = [{"src": source_path, "src_start": 0.0, "src_end": round(duration, 3)}]
        return clips

    # ---- remap SOURCE-time timings onto the CUT (output) timeline ------------
    # `_keep_clips_from_silences` builds the video track in SOURCE time (the clips'
    # own `src_start`/`src_end`); everything ELSE the full montage places — captions,
    # keyword pops, semantic/emotion emoji, SFX, motion-FX beats — is planned against
    # the ORIGINAL words/beats/scenes, which are also in source time. At render time
    # `_prepare_source` concatenates the kept clips into a shorter file, so anything
    # still carrying a source-time stamp fires at the WRONG moment (or after the cut
    # video has already ended). These helpers are the fix: mirrors of
    # `plan_compiler.remap_words`'s containment/shift rule, generalised to spans,
    # single points, and the clip list itself.
    @staticmethod
    def _offset_clips(clips: List[dict]) -> List[dict]:
        """Video-track clips (`src`/`src_start`/`src_end`) with OUTPUT offsets
        computed by accumulating clip order — the exact rule `timeline._norm_video`
        applies at render time, computed here up front so timings can be remapped
        onto the cut BEFORE `build_timeline` runs."""
        out: List[dict] = []
        off = 0.0
        for c in clips:
            d = float(c["src_end"]) - float(c["src_start"])
            out.append({**c, "out_start": round(off, 3), "out_end": round(off + d, 3)})
            off += d
        return out

    @staticmethod
    def _remap_span(start: float, end: float, offset_clips: List[dict]):
        """Map a [start, end] SOURCE-time span onto the cut via the one clip that
        fully contains it — same containment rule as `plan_compiler.remap_words`. A
        span straddling a cut boundary (i.e. partly inside a removed silence) is
        dropped rather than guessed at. Returns (out_start, out_end) or None."""
        for c in offset_clips:
            if start >= c["src_start"] - 1e-6 and end <= c["src_end"] + 1e-6:
                shift = c["out_start"] - c["src_start"]
                return round(start + shift, 3), round(end + shift, 3)
        return None

    @staticmethod
    def _remap_times(times: List[float], offset_clips: List[dict]) -> List[float]:
        """Point-in-time remap (motion-FX beats: glitch/shake/blur-on-cut). Times
        that landed inside a removed silence are dropped."""
        out: List[float] = []
        for t in times:
            mapped = VideoService._remap_span(float(t), float(t), offset_clips)
            if mapped is not None:
                out.append(mapped[0])
        return out

    @staticmethod
    def _remap_spans_dicts(items: List[dict], offset_clips: List[dict]) -> List[dict]:
        """Remap a list of {..., start, end} cues (graphics/keyword pops/stickers)."""
        out: List[dict] = []
        for it in items:
            mapped = VideoService._remap_span(float(it["start"]), float(it["end"]), offset_clips)
            if mapped is None:
                continue
            out.append({**it, "start": mapped[0], "end": mapped[1]})
        return out

    @staticmethod
    def _remap_points_dicts(items: List[dict], offset_clips: List[dict]) -> List[dict]:
        """Remap a list of {..., start} point cues (SFX)."""
        out: List[dict] = []
        for it in items:
            t = float(it["start"])
            mapped = VideoService._remap_span(t, t, offset_clips)
            if mapped is None:
                continue
            out.append({**it, "start": mapped[0]})
        return out

    @staticmethod
    def _plan_full_montage(understanding: dict, offset_clips: List[dict]) -> dict:
        """The rule-based auto-montage engine (analysis → planner → semantics →
        vision highlights), driven ENTIRELY from the cached understanding artifact —
        no audio/video re-decoding, no model, no network — mirroring the auto-montage
        block `_execute_caption_upload` runs (its keyword pops, semantic + emotion
        emoji, SFX, music bed, and motion FX), so the Task-10 pipeline produces the
        SAME quality of "full montage" the existing upload flow already ships instead
        of a regression to a bare captioned video (I1).

        Every cue this returns is in SOURCE time until the very end, where it is
        remapped onto the CUT timeline via `offset_clips` (C1) — a cue that lands
        inside a removed silence is dropped, exactly like a caption word would be.

        Left out on purpose — the two elements that genuinely need I/O this task's
        tests must never touch:
          - LLM param refinement (`director.refine_params`) — a network call to the
            LLM gateway; the deterministic `analysis.classify` profile is used as-is.
          - b-roll cutaways (`_fetch_broll`/`_plan_broll`) — a Pexels network fetch.
        Everything else — keyword pops, semantic + emotion emoji stickers, SFX, the
        music bed, and motion FX (progress bar / glitch / shake / blur-on-cut) — is
        reconstructed here from data the understanding artifact already carries."""
        from app.modules.video import analysis as analysis_lib
        from app.modules.video import planner as planner_lib
        from app.modules.video import semantics as sem_lib
        from app.modules.video import vision as vision_lib

        empty = {"effects": [], "caption_style": None, "music": None,
                 "graphics": [], "sfx": [], "fx": {}}
        words = (understanding.get("speech") or {}).get("words") or []
        duration = float(understanding.get("duration") or 0.0)
        if not words or duration <= 0 or not offset_clips:
            return empty

        beats = [float(b) for b in ((understanding.get("audio") or {}).get("emphasis_beats") or [])]
        scenes = [float(s) for s in ((understanding.get("visual") or {}).get("scenes") or [])]
        emotions = list((understanding.get("visual") or {}).get("emotions") or [])

        # audio_path=None: no re-decode of the source's loudness envelope — classify()
        # degrades that ONE signal to zeros and still returns a real profile from the
        # lexical/pause/beat signals, which the understanding artifact already carries.
        analysis = analysis_lib.classify(words, duration, audio_path=None, beats=beats)
        profile, params = analysis["profile"], analysis["params"]

        sem_cues = sem_lib.match_cues(
            words, min_spacing=float(params.get("semantic_min_spacing", 2.2)),
            max_cues=int(params.get("semantic_max", 8)))
        plan = planner_lib.plan_montage(words, duration, params=params, semantic_cues=sem_cues, beats=beats)
        highlights = vision_lib.detect_highlights(words, duration, emphasis_beats=beats, scenes=scenes)

        fx: Dict = {"progress_bar": True, "progress_color": "0xFACC15"}
        if scenes:
            blur = VideoService._remap_times(scenes[:12], offset_clips)
            if blur:
                fx["blur_cuts"] = blur
        if profile in ("hype", "promo") and highlights:
            tops = [float(h["t"]) for h in sorted(highlights, key=lambda d: -d["score"])[:2]]
            glitch = VideoService._remap_times(tops[:1], offset_clips)
            shake = VideoService._remap_times(tops[:2], offset_clips)
            if glitch:
                fx["glitch_beats"] = glitch
            if shake:
                fx["shake_beats"] = shake

        # keyword pops + semantic stickers (planner.py) — descriptors only (gtype/
        # text/file/palette), the same shape plan_compiler._chips emits for a reel;
        # the actual PNG is (re)built at RENDER time by `_resolve_graphic`, never here.
        raw_graphics: List[dict] = []
        for k in plan.get("keywords", []):
            raw_graphics.append({
                "gtype": "keyword", "text": k["text"], "palette": k.get("palette", "yellow"),
                "start": float(k["start"]), "end": float(k["end"]),
                "x": k.get("x", 0.5), "y": k.get("y", 0.30), "width": 0.4,
                "scale": 1.0, "anim": k.get("anim", "pop"),
            })
        for s in plan.get("stickers", []):
            raw_graphics.append({
                "gtype": "sticker", "file": s.get("file", ""),
                "start": float(s["start"]), "end": float(s["end"]),
                "x": s.get("x", 0.8), "y": s.get("y", 0.4), "width": s.get("width", 0.16),
                "scale": s.get("scale", 1.0), "anim": s.get("anim", "pop"),
            })
        # emotion-matched emoji reactions — straight from the cached
        # understanding.visual.emotions (Task 6 already probed the speaker's face at
        # the clip's highlight moments; each entry already carries its emoji id).
        for e in emotions:
            emoji = e.get("emoji")
            if not emoji:
                continue
            t = float(e.get("t", 0.0))
            raw_graphics.append({
                "gtype": "sticker", "file": emoji, "start": max(0.0, t - 0.1), "end": t + 1.4,
                "x": 0.80, "y": 0.22, "width": 0.15, "scale": 1.0, "anim": "pop",
            })

        raw_sfx = [{"file": c.get("file", ""), "start": float(c.get("start", 0.0)),
                    "volume": float(c.get("volume", 1.0))} for c in plan.get("sfx", [])]

        graphics = VideoService._remap_spans_dicts(raw_graphics, offset_clips)
        sfx = VideoService._remap_points_dicts(raw_sfx, offset_clips)

        music = None
        if params.get("music_enabled", True):
            music = {"mood": params.get("music_mood", "calm"),
                     "gain_db": float(params.get("music_gain_db", -22.0)), "enabled": True}

        return {"effects": plan.get("effects", []), "caption_style": params.get("caption_style"),
                "music": music, "graphics": graphics, "sfx": sfx, "fx": fx}

    @staticmethod
    def _build_full_timeline(understanding: dict, source_path: str, base_params: dict) -> dict:
        """The full-montage timeline straight from the cached understanding artifact:
        a video track with the silence gaps cut out (`_keep_clips_from_silences`),
        captions grouped from the transcript, and the rule-based montage engine's
        cues (`_plan_full_montage`) — every one of them remapped onto the CUT's
        output time (C1), never the source's. `duration` is the SUM of the kept
        clips' lengths, not the source's — the cut is genuinely shorter."""
        from app.modules.video import plan_compiler
        from app.modules.video import timeline as tl_lib
        from app.modules.video.captioning import group_into_phrases

        src_duration = float(understanding.get("duration") or 0.0)
        words = (understanding.get("speech") or {}).get("words") or []
        silences = (understanding.get("audio") or {}).get("silences") or []
        raw_clips = VideoService._keep_clips_from_silences(source_path, src_duration, silences)
        offset_clips = VideoService._offset_clips(raw_clips)
        out_duration = offset_clips[-1]["out_end"] if offset_clips else 0.0

        # words → captions, remapped onto the cut BEFORE grouping into phrases (C1):
        # plan_compiler.remap_words already does exactly this containment+shift, so
        # it's reused rather than re-implemented.
        remapped_words = plan_compiler.remap_words(words, offset_clips) if words and offset_clips else []
        captions: List[dict] = []
        if remapped_words:
            wt = [WordTiming(str(w["word"]), float(w["start"]), float(w["end"])) for w in remapped_words]
            phrases = group_into_phrases(wt, 3)
            captions = [{"start": p["start"], "end": p["end"], "text": p["text"]} for p in phrases]
        else:
            # No word-level timings survived the cut — fall back to segment-level
            # captions, each individually remapped (a segment spanning a cut boundary
            # is dropped, same rule as everything else).
            for seg in (understanding.get("speech") or {}).get("segments") or []:
                mapped = VideoService._remap_span(float(seg["start"]), float(seg["end"]), offset_clips)
                if mapped:
                    captions.append({"start": mapped[0], "end": mapped[1], "text": seg["text"]})

        montage = VideoService._plan_full_montage(understanding, offset_clips)

        effects = list(base_params.get("effects") or [])
        for e in (montage.get("effects") or []):
            if e not in effects:
                effects.append(e)

        base = {**base_params, "source_video": source_path, "duration": out_duration,
                "caption_style": montage.get("caption_style") or "bold_yellow",
                "effects": effects, "fx": montage.get("fx") or {}}
        return tl_lib.build_timeline(
            source_video=source_path, duration=out_duration, base=base,
            captions=captions, graphics=montage.get("graphics") or [], sfx=montage.get("sfx") or [],
            music=montage.get("music"), broll=[], video=raw_clips,
        )

    @staticmethod
    async def _fetch_broll(voiceover_text: str, job_id: str, portrait: bool, on_step=None, queries=None) -> list:
        """Download one Pexels clip per search query.

        Query source, in order: caller-supplied `queries` (the FREE deterministic
        topic match — keeps b-roll content-matched with no key) → the LLM Director →
        a generic fallback. Bounded on every axis so it can NEVER stall the render:
        at most 4 clips, short per-request timeouts, and `on_step(done, total)` fires
        so the progress bar keeps moving while clips download.
        """
        pexels = PexelsProvider()
        if not pexels.enabled:
            logger.info("Pexels not configured (PEXELS_API_KEY) — using colour background.")
            return []
        # 1) queries: caller-supplied topic match wins; else LLM; else a generic set.
        queries = [str(q).strip() for q in (queries or []) if str(q).strip()][:4]
        if not queries:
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
    async def _plan_broll(words: list, duration: float, job_id: str, beats: list) -> list:
        """Pick a few cutaway windows and fetch topic-relevant Pexels clips for them.
        Returns [{path, start, end}] (short cutaways), or [] when unavailable — the engine
        adds b-roll only when it can fetch relevant footage, else the speaker stays full."""
        if duration < 12:            # too short to cut away without feeling choppy
            return []
        text = " ".join(str(w.get("word", "")) for w in (words or [])).strip()
        if not text:
            return []
        from app.modules.video import broll_topics
        topic_queries = broll_topics.queries_for(words, max_n=3)   # content-matched, no key
        logger.info("b-roll topic queries: %s", topic_queries or "(none — LLM/generic fallback)")
        paths = await VideoService._fetch_broll(text, job_id, portrait=True, queries=topic_queries)
        paths = [p for p in paths if p.lower().endswith((".mp4", ".mov", ".webm"))]  # video only
        if not paths:
            return []
        n = min(len(paths), max(2, int(duration // 20)))    # ~1 cutaway per 20s
        paths = paths[:n]
        hold = 1.8
        lo, hi = duration * 0.12, duration * 0.85
        cues = []
        for i, p in enumerate(paths):
            t = lo + (hi - lo) * ((i + 0.5) / n)
            if beats:
                t = min(beats, key=lambda b: abs(b - t))    # snap to an emphasis beat
            s = max(0.0, min(duration - hold - 0.2, t))
            cues.append({"path": p, "start": round(s, 2), "end": round(s + hold, 2)})
        cues.sort(key=lambda c: c["start"])
        out: list = []
        for c in cues:                                       # drop any that overlap
            if out and c["start"] < out[-1]["end"] + 0.5:
                continue
            out.append(c)
        return out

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

        # 0) Silence auto-cut — FIRST, before transcription, so caption timings land on
        # the trimmed timeline automatically. Upload pass only (recaption already runs
        # on the trimmed file). Best-effort: removed=0 → we just keep the original.
        if recipe.get("trim_silence") and not recipe.get("edited_captions") and not recipe.get("trimmed_source"):
            await VideoService._progress(session, job, "Cutting silences", 8)
            from app.providers.video.silence import trim_silence
            trimmed = os.path.join(video_dir, f"trimmed_{job.id}.mp4")
            new_src, removed = await asyncio.to_thread(
                trim_silence, source, trimmed, quality=recipe.get("quality", "high")
            )
            if removed > 0:
                source = new_src
                recipe = {**recipe, "trimmed_source": new_src}
                job.recipe = recipe  # persist so re-caption reuses the trimmed clip
                await session.commit()

        # Re-caption: the user edited the captions in the UI. Skip audio+Whisper
        # entirely and burn their exact edited lines (fixed timings + emoji).
        edited = recipe.get("edited_captions")
        if edited:
            await VideoService._progress(session, job, "Applying your edits", 45)
            words_data = []
            job.transcript = None
            job.voiceover_text = " ".join(str(p.get("text", "")) for p in edited)
        else:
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

        # 2b) AUTO-MONTAGE — analyse THIS clip and edit it to ITS content (no fixed
        # template): classify a content profile, place the semantic emoji+SFX cues a
        # pro editor would (🔥 on "نار", 💰 on "فلوس", …), and size density / caption
        # style / music mood / CTA to the profile. All deterministic — needs NO API key
        # — so it works on a fresh machine; an LLM refine step runs only if a key is set.
        auto_overlay_cues: list = []
        auto_sfx_cues: list = []
        auto_fx: dict = {}  # motion FX (progress bar / glitch / shake / blur) for the caption pass
        timeline_broll: list = []  # b-roll cutaways captured for the persisted editable timeline
        if recipe.get("auto_montage") and not edited and words_data:
            await VideoService._progress(session, job, "Analysing the content", 55)
            from app.modules.video.planner import plan_montage
            from app.modules.video import analysis as analysis_lib
            from app.modules.video import semantics as sem_lib
            from app.modules.video import textcards
            from app.modules.video import overlays as ov_lib0
            from app.modules.video import sfx as sfx_lib0
            duration = max(float(w["end"]) for w in words_data) + 0.8
            # emphasis beats (also used by smart-zoom) so whooshes/keywords land on them
            beats: list = []
            try:
                from app.providers.video.reframe import find_emphasis_beats
                beats = await asyncio.to_thread(find_emphasis_beats, audio_path, duration)
            except Exception as exc:  # noqa: BLE001 — beats are a bonus, never required
                logger.info("emphasis-beat detection skipped: %s", exc)
            # classify the clip → a full parameter set for how to edit it
            analysis = analysis_lib.classify(words_data, duration, audio_path=audio_path, beats=beats)
            profile = analysis["profile"]
            params = analysis["params"]
            # optional LLM refinement of the profile params (best-effort; no-op w/o key)
            try:
                from app.modules.video import director
                refined = await director.refine_params(words_data, profile, params)
                if refined:
                    params = {**params, **refined}
            except Exception as exc:  # noqa: BLE001
                logger.info("LLM montage refinement skipped: %s", exc)
            # semantic word→emoji+sfx cues at the profile's density
            sem_cues = sem_lib.match_cues(
                words_data, min_spacing=float(params.get("semantic_min_spacing", 2.2)),
                max_cues=int(params.get("semantic_max", 8)))
            await VideoService._progress(session, job, f"Editing ({profile})", 58)
            plan = plan_montage(words_data, duration, params=params, semantic_cues=sem_cues, beats=beats)
            # profile drives caption style + effects + music mood
            eff = list(recipe.get("effects") or [])
            for e in plan.get("effects", []):
                if e not in eff:
                    eff.append(e)
            cap_now = dict(recipe.get("captions") or {})
            if params.get("caption_style"):
                cap_now["style"] = params["caption_style"]
            recipe = {
                **recipe, "effects": eff, "captions": cap_now,
                "music": bool(recipe.get("music", True)) and bool(params.get("music_enabled", True)),
                "music_mood": params.get("music_mood", "calm"),
                "music_gain_db": float(params.get("music_gain_db", -22.0)),
                "montage_profile": profile,
            }
            # ── AI VISION ANALYSIS — SEE the clip like an editor (free, offline) ──
            # Scenes (cut points), person presence, ranked highlight moments and the
            # speaker's on-screen EMOTION. Drives sparse, content-matched motion FX +
            # the right reaction emoji at the right time. All best-effort — never blocks.
            scenes: list = []
            highlights: list = []
            emos: list = []
            try:
                from app.modules.video import vision as vision_lib
                from app.modules.video import emotion as emotion_lib
                await VideoService._progress(session, job, "Watching the video (AI vision)", 56)
                scenes = await asyncio.to_thread(vision_lib.detect_scenes, source)
                persons = await asyncio.to_thread(vision_lib.detect_persons, source)
                highlights = vision_lib.detect_highlights(
                    words_data, duration, emphasis_beats=beats, scenes=scenes)
                # read the speaker's expression AT the strongest moments → react to it
                probe_times = [h["t"] for h in highlights] or None
                emos = await asyncio.to_thread(emotion_lib.detect_emotions, source, probe_times)
                # ---- motion FX plan (SPARSE — a pro uses these as rare accents) ----
                auto_fx["progress_bar"] = True
                auto_fx["progress_color"] = "0xFACC15"
                if scenes:                       # real shot changes → a quick blur whip on each cut
                    auto_fx["blur_cuts"] = scenes[:12]
                if profile in ("hype", "promo") and highlights:
                    tops = [h["t"] for h in sorted(highlights, key=lambda d: -d["score"])[:2]]
                    auto_fx["glitch_beats"] = tops[:1]   # ONE glitch on the single biggest beat
                    auto_fx["shake_beats"] = tops[:2]    # a light impact shake on the top two
                # ---- emotion-matched emoji stickers (content-aware reactions) ----
                emo_added = 0
                for e in emos:
                    sp = ov_lib0.resolve(e.get("emoji", "")) if e.get("emoji") else None
                    if sp:
                        auto_overlay_cues.append({
                            "gtype": "sticker", "file": e.get("emoji", ""),
                            "path": sp, "start": max(0.0, float(e["t"]) - 0.1),
                            "end": float(e["t"]) + 1.4, "x": 0.80, "y": 0.22,
                            "width": 0.15, "scale": 1.0, "anim": "pop",
                            "opacity": 1.0, "rotate": 0.0})
                        emo_added += 1
                # compact summary persisted ON THE JOB (transparency / debugging) —
                # written to job.recipe (the DB column) so the UI/poll can read it back.
                job.recipe = {**(job.recipe or {}), "montage_analysis": {
                    "scenes": len(scenes), "person": bool(persons.get("present")),
                    "highlights": len(highlights),
                    "emotions": [f"{o['emotion']}@{o['t']}s" for o in emos][:6]}}
                logger.info(
                    "vision[%s]: %d scene(s), person=%s, %d highlight(s), %d emotion→emoji; fx=%s",
                    profile, len(scenes), persons.get("present"), len(highlights), emo_added,
                    {k: v for k, v in auto_fx.items() if k != "progress_color"})
            except Exception as exc:  # noqa: BLE001 — vision analysis is a bonus, never required
                logger.warning("AI vision analysis skipped: %s", exc)
                auto_fx = {"progress_bar": True}

            # ── AI DIRECTOR (opt-in): plan a full creative cut from the one-line goal,
            # then PAUSE for approval. Best-effort — if the LLM is unavailable or returns
            # nothing usable, we fall straight through to the rule-based montage below so
            # the user always gets a video. See docs/superpowers/specs/2026-07-30-ai-director-design.md.
            if recipe.get("director") and not recipe.get("plan_approved"):
                await VideoService._progress(session, job, "AI Director planning the cut", 52)
                director_plan = None
                content_map_obj = None
                try:
                    from app.modules.video import content_map as cmap_lib
                    from app.modules.video.director import plan_edit
                    content_map_obj = cmap_lib.build_content_map(
                        words_data, duration, language=recipe.get("language", "ar"),
                        scenes=scenes, highlights=highlights,
                        emotions=[{"t": e["t"], "emotion": e["emotion"]} for e in emos],
                        beats=beats)
                    director_plan = await plan_edit(
                        content_map_obj, recipe.get("goal", ""), recipe.get("length_hint"))
                except Exception as exc:  # noqa: BLE001 — planning is best-effort
                    logger.warning("director planning skipped: %s", exc)
                if director_plan and content_map_obj:
                    gfx_dir = os.path.join(settings.storage_dir, "director", str(job.id))
                    preview = VideoService._director_preview(source, director_plan, content_map_obj, gfx_dir)
                    job.recipe = {**(job.recipe or {}), "plan": director_plan,
                                  "content_map": content_map_obj, "words_data": words_data,
                                  "plan_preview": preview}
                    job.status = "awaiting_plan_approval"
                    job.stage = "Plan ready"
                    job.progress = 55
                    await session.commit()
                    logger.info("director: plan proposed for job %s (keep=%d) — awaiting approval",
                                job.id, len(director_plan["keep"]))
                    return
                logger.info("director: no usable plan — falling back to rule-based montage")

            # keyword pops → transparent PNGs sized to a CONSTANT on-screen height
            kw_dir = os.path.join(settings.storage_dir, "textcards", str(job.id))
            for k in plan.get("keywords", []):
                png = textcards.render_keyword(k["text"], kw_dir, palette=k.get("palette", "yellow"))
                if not png:
                    continue
                try:
                    pw, ph = textcards.measure_frame_width(png)
                    wfrac = max(0.22, min(0.78, (pw / max(1, ph)) * 0.10 * 1.78))
                except Exception:  # noqa: BLE001
                    wfrac = 0.5
                auto_overlay_cues.append({
                    "gtype": "keyword", "text": k["text"], "palette": k.get("palette", "yellow"),
                    "path": png, "start": k["start"], "end": k["end"],
                    "x": k.get("x", 0.5), "y": k.get("y", 0.30), "width": round(wfrac, 3),
                    "scale": 1.0, "anim": k.get("anim", "pop"), "opacity": 1.0, "rotate": 0.0,
                })
            # semantic emoji stickers → resolve builtin ids to on-disk PNGs
            ov_lib0.ensure_library()
            for s in plan.get("stickers", []):
                sp = ov_lib0.resolve(s.get("file", ""))
                if sp:
                    auto_overlay_cues.append({
                        "gtype": "sticker", "file": s.get("file", ""),
                        "path": sp, "start": s["start"], "end": s["end"],
                        "x": s.get("x", 0.8), "y": s.get("y", 0.4), "width": s.get("width", 0.16),
                        "scale": s.get("scale", 1.0), "anim": s.get("anim", "pop"),
                        "opacity": 1.0, "rotate": 0.0,
                    })
            # SFX → resolve library ids (pop/whoosh/ding/…) to on-disk paths
            sfx_lib0.ensure_library()
            for c in plan.get("sfx", []):
                p = sfx_lib0.resolve(c.get("file", ""))
                if p:
                    auto_sfx_cues.append({"path": p, "start": float(c.get("start", 0.0)),
                                          "volume": float(c.get("volume", 1.0))})
            logger.info(
                "auto-montage[%s]: %d overlay(s) (%d keyword + %d sticker), %d sfx, style=%s music=%s",
                profile, len(auto_overlay_cues), len(plan.get("keywords", [])),
                len(plan.get("stickers", [])), len(auto_sfx_cues),
                cap_now.get("style"), params.get("music_mood"))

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
            phrases=edited or None,
            reframe=bool(recipe.get("reframe")),
            orientation=recipe.get("orientation", "auto"),
            quality=recipe.get("quality", "high"),
            punch_in=float(recipe.get("punch_in", 1.0)),
            grade=bool(recipe.get("grade")),
            fx=auto_fx,
            on_progress=lambda fr: holder.update(frac=fr),
        ))
        while not render.done():
            await asyncio.sleep(1.5)
            await VideoService._progress(session, job, "Rendering", min(97, 60 + round(37 * holder["frac"])))
        await render  # surface any render exception

        # 3a) b-roll cutaways: relevant stock footage cut OVER the speaker on a few beats —
        # the "external footage" a pro editor adds. Best-effort; never blocks the render.
        if recipe.get("broll") and words_data and "duration" in locals():
            try:
                broll_cues = await VideoService._plan_broll(
                    words_data, duration, job.id, locals().get("beats") or [])
                timeline_broll = broll_cues or []
                if broll_cues:
                    await VideoService._progress(session, job, "Adding b-roll footage", 95)
                    brolled = os.path.join(video_dir, f"captioned_{job.id}_broll.mp4")
                    out_path = await asyncio.to_thread(
                        composer.insert_broll, out_path, broll_cues, brolled,
                        quality=recipe.get("quality", "high"))
            except Exception as exc:  # noqa: BLE001 — b-roll is a bonus, never required
                logger.warning("b-roll step skipped: %s", exc)

        # 3b) burn placed image/sticker overlays (timeline) — animated pop/slide/etc.
        # This re-encodes the video (compositing on top of the captions), so it must
        # run BEFORE the sfx pass (which copies the video stream untouched).
        from app.modules.video import overlays as ov_lib
        from app.providers.video.overlays import render_overlays
        ov_cues = []
        for o in (recipe.get("overlay_cues") or []):
            path = ov_lib.resolve(o.get("file", ""))
            if path:
                ov_cues.append({**o, "path": path})
        ov_cues.extend(auto_overlay_cues)  # auto-montage keyword pops (already resolved)
        if ov_cues:
            await VideoService._progress(session, job, "Adding images & stickers", 96)
            over = os.path.join(video_dir, f"captioned_{job.id}_ov.mp4")
            holder2 = {"frac": 0.0}
            ov_task = asyncio.create_task(asyncio.to_thread(
                render_overlays, out_path, ov_cues, over,
                quality=recipe.get("quality", "high"),
                on_progress=lambda fr: holder2.update(frac=fr),
            ))
            while not ov_task.done():
                await asyncio.sleep(1.5)
                await VideoService._progress(
                    session, job, "Adding images & stickers",
                    min(97, 96 + round(1 * holder2["frac"])))
            out_path = await ov_task

        # 4) mix in placed sound effects (timeline) — a quick 2nd pass that copies
        # the video and only re-encodes audio, so the burned captions stay untouched.
        from app.modules.video import sfx as sfx_lib
        cues = []
        for c in (recipe.get("sfx_cues") or []):
            path = sfx_lib.resolve(c.get("file", ""))
            if path:
                cues.append({"path": path, "start": float(c.get("start", 0.0)),
                             "volume": float(c.get("volume", 1.0))})
        cues.extend(auto_sfx_cues)  # auto-montage whoosh/pop cues (already resolved)
        if cues:
            await VideoService._progress(session, job, "Adding sound effects", 98)
            mixed = os.path.join(video_dir, f"captioned_{job.id}_sfx.mp4")
            await asyncio.to_thread(composer.mix_sfx, out_path, cues, mixed)
            out_path = mixed

        # 5) background-music bed + master to −14 LUFS (auto-montage default / opt-in).
        # Runs last: it copies the video stream and only rebuilds the audio, ducking
        # the music under the voice so speech stays crystal-clear.
        if recipe.get("music"):
            from app.modules.video import music as music_lib
            bed = music_lib.bed_for_mood(recipe.get("music_mood"))
            if bed:
                mood = recipe.get("music_mood", "calm")
                await VideoService._progress(session, job, f"Adding music ({mood})", 99)
                scored = os.path.join(video_dir, f"captioned_{job.id}_music.mp4")
                out_path = await asyncio.to_thread(
                    composer.mix_music, out_path, bed, scored,
                    gain_db=float(recipe.get("music_gain_db", -19.0)))

        # ── Persist the EDITABLE TIMELINE (single source of truth) for auto-montage
        # jobs: every element the engine placed — base framing/grade/FX, captions,
        # keyword pops, stickers, SFX, music, b-roll — recorded as tracks+clips so the
        # human editor can load it, tweak ANY element, and re-render losslessly. The
        # transient render above is just the first preview of this timeline.
        if recipe.get("auto_montage") and words_data and "duration" in locals():
            try:
                from app.modules.video import timeline as tl_lib
                from app.modules.video.captioning import group_into_phrases
                from app.domain.ports.media import WordTiming
                wt = [WordTiming(w["word"], w["start"], w["end"]) for w in words_data]
                cap_phrases = group_into_phrases(
                    wt, int((recipe.get("captions") or {}).get("words_per_phrase", 3)))
                tl = tl_lib.build_timeline(
                    source_video=source, duration=duration,
                    base={
                        "source_video": source, "duration": duration,
                        "punch_in": float(recipe.get("punch_in", 1.0)),
                        "grade": bool(recipe.get("grade")),
                        "effects": list(recipe.get("effects") or []),
                        "reframe": bool(recipe.get("reframe")),
                        "orientation": recipe.get("orientation", "auto"),
                        "quality": recipe.get("quality", "high"),
                        "caption_style": (recipe.get("captions") or {}).get("style", "bold_yellow"),
                        "fx": auto_fx,
                    },
                    captions=[{"start": p["start"], "end": p["end"], "text": p["text"]}
                              for p in cap_phrases],
                    graphics=auto_overlay_cues, sfx=auto_sfx_cues,
                    music=({"mood": recipe.get("music_mood", "calm"),
                            "gain_db": float(recipe.get("music_gain_db", -19.0)),
                            "enabled": True} if recipe.get("music") else None),
                    broll=timeline_broll,
                )
                job.recipe = {**(job.recipe or {}), "timeline": tl}
                logger.info("timeline persisted: %d caption / %d graphic / %d sfx / %d broll",
                            len(cap_phrases), len(auto_overlay_cues), len(auto_sfx_cues),
                            len(timeline_broll))
            except Exception as exc:  # noqa: BLE001 — timeline is a bonus, never blocks
                logger.warning("timeline build skipped: %s", exc)

        job.outputs = [{"format": "captioned", "url": _media_url(out_path), "path": out_path}]
        job.status = "completed"
        job.stage = "Done"
        job.progress = 100
        await session.commit()
        logger.info("Caption-upload job %s completed", job.id)

    @staticmethod
    def _resolve_graphic(g: dict, gfx_dir: str, ov_lib) -> Optional[str]:
        """Turn a timeline graphic clip into an on-disk PNG path, REBUILDING it when the
        user edited its text/params (keyword pops + motion GFX), else using its file/path."""
        gtype = g.get("gtype", "sticker")
        try:
            if gtype == "keyword" and g.get("text"):
                from app.modules.video import textcards
                return textcards.render_keyword(g["text"], gfx_dir, palette=g.get("palette", "yellow"))
            if gtype in ("lower_third", "callout", "arrow", "circle", "chip"):
                from app.modules.video import motion
                acc = g.get("accent", "yellow")
                if gtype == "lower_third":
                    return motion.lower_third(g.get("text", ""), gfx_dir, subtitle=g.get("subtitle", ""), accent=acc)
                if gtype == "callout":
                    return motion.callout(g.get("text", ""), gfx_dir, accent=acc, tail=g.get("tail", "down"))
                if gtype == "arrow":
                    return motion.arrow(gfx_dir, direction=g.get("direction", "right"), accent=acc)
                if gtype == "circle":
                    return motion.circle_highlight(gfx_dir, accent=g.get("accent", "red"))
                if gtype == "chip":
                    return motion.chip(g.get("text", ""), gfx_dir, accent=acc)
        except Exception as exc:  # noqa: BLE001 — a bad graphic can't lose the render
            logger.warning("graphic rebuild failed (%s): %s", gtype, exc)
        # Sticker/other: prefer resolving the library `file` id (so changing the emoji
        # takes effect even though a stale `path` is still attached), else the path.
        if g.get("file"):
            resolved = ov_lib.resolve(g["file"])
            if resolved:
                return resolved
        p = g.get("path")
        if p and os.path.exists(p):
            return p
        return None

    @staticmethod
    def _director_preview(source_video: str, plan: dict, content_map: dict, out_dir: str) -> dict:
        """Cheap approval preview: the kept-segment outline + one thumbnail per kept segment
        (best-effort — thumbnails degrade to [] and NEVER raise)."""
        segs = {s["id"]: s for s in content_map.get("segments", [])}
        outline, thumbs = [], []
        for k in plan.get("keep", []):
            s = segs.get(k["segment_id"])
            if not s:
                continue
            outline.append({"segment_id": s["id"], "start": s["start"], "end": s["end"],
                            "text": s["text"]})
            thumb = VideoService._extract_thumb(source_video, (s["start"] + s["end"]) / 2.0, out_dir)
            if thumb:
                thumbs.append(thumb)
        return {"outline": outline, "target_seconds": plan.get("target_seconds"),
                "reasoning": plan.get("reasoning", ""), "thumbnails": thumbs}

    @staticmethod
    def _extract_thumb(source_video: str, t: float, out_dir: str):
        """One ffmpeg frame at time t → a media URL, or None on any failure."""
        try:
            import subprocess
            import uuid

            from app.providers.video.composer import _bind_ffmpeg
            _bind_ffmpeg()
            exe = os.environ.get("FFMPEG_BINARY", "ffmpeg")
            os.makedirs(out_dir, exist_ok=True)
            dst = os.path.join(out_dir, f"thumb_{uuid.uuid4().hex[:8]}.jpg")
            cmd = [exe, "-hide_banner", "-y", "-ss", f"{max(0.0, t):.2f}",
                   "-i", os.path.abspath(source_video), "-frames:v", "1",
                   "-vf", "scale=240:-1", dst]
            if subprocess.run(cmd, capture_output=True, text=True).returncode == 0 and os.path.exists(dst):
                return _media_url(dst)
        except Exception as exc:  # noqa: BLE001
            logger.info("thumb extract skipped (%s)", exc)
        return None

    @staticmethod
    def _prepare_source(tl: dict, cuts_dir: str) -> str:
        """The file the render passes should read. A timeline WITH a video track is
        materialised by cutting+concatenating its clips, cached under a hash of the
        track so a caption-only edit never re-cuts. Legacy timelines (no video track)
        return their source untouched.

        Cuts to a `.part` sidecar and only `os.replace`s it onto the real cache path on
        success (cleaning the `.part` up on failure) — otherwise a cut killed/OOM'd mid-
        concat would leave a truncated `cut_<hash>.mp4` that `os.path.exists` would then
        treat as a cache hit FOREVER, feeding a corrupt file to every later render of
        this exact cut with no way to invalidate it."""
        import hashlib
        import json as _json

        from app.modules.video import timeline as tl_lib

        explicit = tl_lib.track(tl, "video")
        if not explicit:
            return str((tl.get("base") or {}).get("source_video") or "")
        clips = tl_lib.video_clips(tl)
        key = hashlib.sha1(
            _json.dumps([[c["src"], c["src_start"], c["src_end"]] for c in clips],
                        sort_keys=True).encode()).hexdigest()[:16]
        os.makedirs(cuts_dir, exist_ok=True)
        out_path = os.path.join(cuts_dir, f"cut_{key}.mp4")
        if os.path.exists(out_path):
            logger.info("cut cache hit: %s", out_path)
            return out_path
        ordered = [{"id": i, "src_start": c["src_start"], "src_end": c["src_end"],
                    "out_start": c["out_start"], "out_end": c["out_end"]}
                   for i, c in enumerate(clips)]
        part_path = out_path + ".part"
        try:
            _ffmpeg_cut_concat(ordered, clips[0]["src"], part_path)
        except Exception:
            if os.path.exists(part_path):
                try:
                    os.remove(part_path)
                except OSError:
                    pass
            raise
        os.replace(part_path, out_path)
        return out_path

    @staticmethod
    async def _execute_timeline_render(session, repo: VideoJobRepository, job: VideoJob) -> None:
        """Render the final video FROM an edited timeline. Drives the same composer passes
        as the auto-montage — captions+framing+FX → b-roll → graphics → SFX → music — but
        every parameter comes from the timeline the human edited, so nothing is ever lost.

        Step 0 materialises the video track's cut list (if any) into a concrete file via
        `_prepare_source`, cached by content hash so a caption-only edit never re-cuts.

        A legacy timeline (no video track) that fails to resolve its source falls back
        to `base.source_video` untouched — there's nothing to mismatch, it's the same
        file either way. A timeline WITH an explicit video track that fails to cut does
        NOT fall back to the untouched source (founder ruling, 2026-08-16): captions/
        graphics on this timeline are timed in the CUT's output space, so rendering the
        original would silently stack e.g. a 30s reel's captions onto the head of a
        10-minute source — a broken video the user could actually publish. Failing the
        job protects the user's work without shipping something wrong."""
        from app.modules.video import timeline as tl_lib
        from app.modules.video import overlays as ov_lib
        from app.modules.video import sfx as sfx_lib
        from app.modules.video import music as music_lib
        from app.providers.video.overlays import render_overlays

        recipe = job.recipe or {}
        tl = tl_lib.normalize(recipe.get("timeline") or {})
        base = tl.get("base") or {}
        has_video_track = bool(tl_lib.track(tl, "video"))
        cuts_dir = os.path.join(settings.storage_dir, "cuts")
        try:
            source = VideoService._prepare_source(tl, cuts_dir)
        except Exception as exc:  # noqa: BLE001
            if has_video_track:
                logger.warning("cut failed for an explicit video track (%s); failing the render", exc)
                raise BadRequestError(
                    "معلش، إحنا بنواجه مشكلة إننا نقص الفيديو بتاعك دلوقتي. جرّب "
                    "تاني بعد شوية، وإذا المشكلة استمرت كلّم الدعم."
                ) from exc
            logger.warning("cut failed (%s); rendering the full source", exc)
            source = str(base.get("source_video") or "")
        if not source or not os.path.exists(source):
            raise BadRequestError("The source video for this timeline is no longer available.")
        video_dir = os.path.join(settings.storage_dir, "videos")
        os.makedirs(video_dir, exist_ok=True)
        composer = MoviePyComposer()
        quality = base.get("quality", "high")

        caps = tl_lib.track(tl, "caption")
        phrases = [{"text": c["text"], "start": c["start"], "end": c["end"]} for c in caps]
        job.transcript = None
        job.voiceover_text = " ".join(c["text"] for c in caps)

        # 1) captions + base framing / grade / motion-FX (single pass)
        await VideoService._progress(session, job, "Rendering timeline", 15)
        out_path = os.path.join(video_dir, f"captioned_{job.id}.mp4")
        holder = {"frac": 0.0}
        render = asyncio.create_task(asyncio.to_thread(
            composer.caption_video,
            source_path=source, words=[], output_path=out_path,
            caption_style=base.get("caption_style", "bold_yellow"),
            phrases=phrases or None, effects=list(base.get("effects") or []),
            reframe=bool(base.get("reframe")), orientation=base.get("orientation", "auto"),
            quality=quality, punch_in=float(base.get("punch_in", 1.0)),
            grade=bool(base.get("grade")), fx=base.get("fx") or {},
            on_progress=lambda fr: holder.update(frac=fr),
        ))
        while not render.done():
            await asyncio.sleep(1.5)
            await VideoService._progress(session, job, "Rendering timeline", min(70, 15 + round(55 * holder["frac"])))
        await render

        # 2) b-roll cutaways
        broll = [{"path": b["path"], "start": b["start"], "end": b["end"]}
                 for b in tl_lib.track(tl, "broll") if os.path.exists(b.get("path", ""))]
        if broll:
            await VideoService._progress(session, job, "Adding b-roll", 78)
            brolled = os.path.join(video_dir, f"captioned_{job.id}_broll.mp4")
            out_path = await asyncio.to_thread(composer.insert_broll, out_path, broll, brolled, quality=quality)

        # 3) graphics: keyword pops / stickers / motion GFX (rebuilt if edited) → overlay pass
        gfx_dir = os.path.join(settings.storage_dir, "textcards", str(job.id))
        ov_lib.ensure_library()
        ov_cues = []
        for g in tl_lib.track(tl, "graphic"):
            path = VideoService._resolve_graphic(g, gfx_dir, ov_lib)
            if path:
                ov_cues.append({"path": path, "start": g["start"], "end": g["end"],
                                "x": g["x"], "y": g["y"], "width": g["width"], "scale": g["scale"],
                                "anim": g["anim"], "opacity": g["opacity"], "rotate": g["rotate"]})
        if ov_cues:
            await VideoService._progress(session, job, "Adding graphics", 88)
            over = os.path.join(video_dir, f"captioned_{job.id}_ov.mp4")
            out_path = await asyncio.to_thread(render_overlays, out_path, ov_cues, over, quality=quality)

        # 4) sound effects
        sfx_lib.ensure_library()
        cues = []
        for s in tl_lib.track(tl, "sfx"):
            p = s.get("path") or sfx_lib.resolve(s.get("file", ""))
            if p and os.path.exists(p):
                cues.append({"path": p, "start": s["start"], "volume": s["volume"]})
        if cues:
            await VideoService._progress(session, job, "Adding sound effects", 93)
            mixed = os.path.join(video_dir, f"captioned_{job.id}_sfx.mp4")
            out_path = await asyncio.to_thread(composer.mix_sfx, out_path, cues, mixed)

        # 5) music bed
        mtrack = tl_lib.track(tl, "music")
        if mtrack and mtrack[0].get("enabled", True):
            m = mtrack[0]
            bed = m["path"] if m.get("path") and os.path.exists(m.get("path", "")) else music_lib.bed_for_mood(m.get("mood"))
            if bed:
                await VideoService._progress(session, job, "Adding music", 97)
                scored = os.path.join(video_dir, f"captioned_{job.id}_music.mp4")
                out_path = await asyncio.to_thread(composer.mix_music, out_path, bed, scored, gain_db=float(m.get("gain_db", -19.0)))

        job.recipe = {**(job.recipe or {}), "timeline": tl}  # persist the normalized edited timeline
        job.outputs = [{"format": "captioned", "url": _media_url(out_path), "path": out_path}]
        job.status = "completed"
        job.stage = "Done"
        job.progress = 100
        await session.commit()
        logger.info("Timeline-render job %s completed", job.id)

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
