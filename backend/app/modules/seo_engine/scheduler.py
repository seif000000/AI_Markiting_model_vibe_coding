"""In-process scheduler for the SEO/GEO autopilot.

No Celery/Redis/APScheduler — for a single-server deployment an asyncio loop
started in the app lifespan is the simplest thing that works. Every tick it asks
the DB for autopilots whose `next_run_at` is due and runs their cycles
sequentially (crawls are heavy; we don't want a thundering herd).

Because it lives in the process, it stops when the server stops — so on startup
we also reset any run left 'running' by a crash/reload (see database.py), exactly
like the video jobs. Durable queuing (survive restarts, multi-worker) is a later
upgrade behind this same interface.
"""
from __future__ import annotations

import asyncio
from datetime import timedelta

from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.core.logging import get_logger
from app.infrastructure.repositories.seo_engine_repo import SeoEngineConfigRepository
from app.modules.seo_engine.service import SeoEngineService, _now

logger = get_logger(__name__)


async def _tick() -> int:
    """Run every due autopilot once. Returns how many cycles were kicked off."""
    async with AsyncSessionLocal() as session:
        configs = SeoEngineConfigRepository(session)
        due = await configs.due(_now())
        if not due:
            return 0
        # Claim each config up front (bump next_run_at by a full interval) BEFORE
        # running, so a long cycle or a crash mid-tick can't cause a re-fire storm.
        claimed = []
        for cfg in due:
            cfg.next_run_at = _now() + timedelta(hours=cfg.interval_hours)
            claimed.append((cfg.id, cfg.workspace_id, cfg.project_id))
        await session.commit()

    kicked = 0
    for _cfg_id, workspace_id, project_id in claimed:
        try:
            async with AsyncSessionLocal() as s2:
                run = await SeoEngineService(s2).submit_run(
                    workspace_id, project_id, trigger="scheduled"
                )
                await s2.commit()
                run_id = run.id
            # Run the cycle inline (sequential) — it owns its own session.
            await SeoEngineService.run_cycle(run_id)
            kicked += 1
        except Exception:  # noqa: BLE001
            logger.exception("Scheduled cycle for project %s failed to start", project_id)
    if kicked:
        logger.info("SEO autopilot: ran %d scheduled cycle(s)", kicked)
    return kicked


async def scheduler_loop(stop: asyncio.Event) -> None:
    tick_seconds = max(15, int(getattr(settings, "seo_engine_tick_seconds", 60)))
    logger.info("SEO autopilot scheduler started (tick=%ss).", tick_seconds)
    while not stop.is_set():
        try:
            await _tick()
        except Exception:  # noqa: BLE001
            logger.exception("SEO autopilot tick errored (continuing).")
        try:
            await asyncio.wait_for(stop.wait(), timeout=tick_seconds)
        except asyncio.TimeoutError:
            pass  # normal — time for the next tick
    logger.info("SEO autopilot scheduler stopped.")
