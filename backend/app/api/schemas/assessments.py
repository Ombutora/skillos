from datetime import datetime

from app.api.schemas.common import ORM


class ReportOut(ORM):
    id: str
    session_id: str
    learner_id: str
    skill_id: str
    version_id: str
    mode: str
    metrics: dict
    session_level: str
    rule_trace: list
    narrative: str
    created_at: datetime


class CompetencyOut(ORM):
    skill_id: str
    level: str
    attempts: int
    completions: int
    evidence: dict
    updated_at: datetime
