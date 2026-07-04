from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.errors import BadRequestError
from app.modules.auth.deps import AuthContext, get_current_context
from app.modules.exports.report_renderer import SUPPORTED, render
from app.modules.website_analyzer.service import AnalyzerService

router = APIRouter(prefix="/projects/{project_id}/analyze", tags=["exports"])


@router.get("/{crawl_id}/export")
async def export_report(
    project_id: str,
    crawl_id: str,
    format: str = Query("html", description=f"One of: {', '.join(SUPPORTED)}"),
    ctx: AuthContext = Depends(get_current_context),
    db: AsyncSession = Depends(get_db),
):
    """Download a completed analysis as json / md / html."""
    run = await AnalyzerService(db).get_scoped(ctx.workspace_id, crawl_id)
    if run.status != "completed" or not run.report:
        raise BadRequestError(f"Analysis is '{run.status}', not ready to export yet.")
    try:
        out = render(run.report, format, name=f"analysis_{crawl_id[:8]}")
    except ValueError as exc:
        raise BadRequestError(str(exc)) from exc
    return Response(
        content=out.content,
        media_type=out.media_type,
        headers={"Content-Disposition": f'attachment; filename="{out.filename}"'},
    )
