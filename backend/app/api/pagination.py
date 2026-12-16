from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session

from app.api.schemas.common import Page

MAX_LIMIT = 100


def paginate(db: Session, stmt: Select, limit: int, offset: int, scalars: bool = True) -> Page:
    """Count and slice in the database instead of loading every row into memory.

    `stmt` must already carry its ORDER BY so pages are stable. With scalars=False the
    items are full rows (for statements that select more than one entity)."""
    limit = max(1, min(limit, MAX_LIMIT))
    offset = max(0, offset)
    total = db.scalar(select(func.count()).select_from(stmt.order_by(None).subquery()))
    sliced = stmt.limit(limit).offset(offset)
    items = db.scalars(sliced).all() if scalars else db.execute(sliced).all()
    return Page(items=items, total=total or 0, limit=limit, offset=offset)
