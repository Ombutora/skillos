from datetime import datetime

from pydantic import Field

from app.api.schemas.common import ORM


class VideoOut(ORM):
    id: str
    title: str
    original_filename: str
    content_type: str
    size_bytes: int
    duration_s: float | None
    metadata_: dict = Field(serialization_alias="metadata")
    created_at: datetime


class JobOut(ORM):
    id: str
    video_id: str
    kind: str
    status: str
    stage: str
    progress: float
    result: dict
    error: str | None
    created_at: datetime
