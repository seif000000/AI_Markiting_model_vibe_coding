from app.core.database import _DEV_COLUMNS
from app.infrastructure.models.video import VideoJob, VideoSource
from app.infrastructure.repositories.video_source_repo import VideoSourceRepository


def test_video_source_columns():
    cols = VideoSource.__table__.columns
    for name in ("workspace_id", "project_id", "path", "duration", "language",
                 "goal", "status", "stage", "progress", "error", "understanding"):
        assert name in cols, name
    assert VideoSource.__tablename__ == "video_sources"


def test_video_job_gains_output_columns():
    cols = VideoJob.__table__.columns
    for name in ("source_id", "kind", "hook_text", "title", "plan_reason"):
        assert name in cols, name
    assert cols["source_id"].nullable is True          # legacy rows keep working


def test_new_columns_are_registered_for_dev_backfill():
    registered = {name for name, _ddl in _DEV_COLUMNS["video_jobs"]}
    assert {"source_id", "kind", "hook_text", "title", "plan_reason"} <= registered


def test_repository_is_wired():
    assert VideoSourceRepository.model is VideoSource
    assert hasattr(VideoSourceRepository, "list_for_project")
