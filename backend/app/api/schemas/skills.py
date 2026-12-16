from datetime import datetime

from pydantic import BaseModel

from app.api.schemas.common import ORM


class SkillCreateIn(BaseModel):
    graph: dict
    change_note: str = ""


class SkillUpdateIn(BaseModel):
    graph: dict
    change_note: str = ""


class PublishIn(BaseModel):
    acknowledged_warnings: list[str] = []  # warning codes (code:step_id) the expert has reviewed
    comment: str = ""


class SkillOut(ORM):
    id: str
    slug: str
    title: str
    summary: str
    domain: str
    difficulty: str
    published_version_id: str | None
    created_at: datetime


class VersionOut(ORM):
    id: str
    version_number: int
    status: str
    graph: dict
    validation_report: dict
    source_video_id: str | None
    approved_by: str | None
    approved_at: datetime | None
    change_note: str
    created_at: datetime


class SkillDetailOut(SkillOut):
    versions: list[VersionOut]
