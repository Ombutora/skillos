from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session

from app.api.schemas import Page

MAX_LIMIT = 100


def paginate(db: Session, stmt: Select, limit: int, offset: int) -> Page:
    """Count and slice in the database instead of loading every row into memory.

    `stmt` must already carry its ORDER BY so pages are stable."""
    limit = max(1, min(limit, MAX_LIMIT))
    offset = max(0, offset)
    total = db.scalar(select(func.count()).select_from(stmt.order_by(None).subquery()))
    items = db.scalars(stmt.limit(limit).offset(offset)).all()
    return Page(items=items, total=total or 0, limit=limit, offset=offset)
