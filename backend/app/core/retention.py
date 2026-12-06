"""Retention for camera frames uploaded as session evidence.

Frames are kept only as long as `evidence_frame_retention_days` allows. The verdicts,
observations and scores derived from them stay; only the image files are removed and
`ActionObservation.frame_path` is cleared, so nothing points at a deleted file.
"""

import logging
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models import ActionObservation

log = logging.getLogger(__name__)


def purge_expired_frames(db: Session, now: datetime | None = None) -> int:
    """Delete session frames older than the retention window. Returns the number of files removed.

    A retention of 0 days or less keeps frames forever."""
    s = get_settings()
    days = s.evidence_frame_retention_days
    if days <= 0:
        return 0
    now = now or datetime.now(UTC)
    cutoff = now - timedelta(days=days)
    removed = 0

    rows = db.execute(select(ActionObservation.id, ActionObservation.frame_path)
                      .where(ActionObservation.frame_path.is_not(None), ActionObservation.created_at < cutoff)).all()
    for _, path in rows:
        try:
            p = Path(path)
            if p.is_file():
                p.unlink()
                removed += 1
        except OSError as e:
            log.warning("could not delete expired frame %s: %s", path, e)
    if rows:
        db.execute(update(ActionObservation).where(ActionObservation.id.in_([r[0] for r in rows]))
                   .values(frame_path=None))
        db.commit()

    # Frames saved for a request that never produced an observation (e.g. the AI call failed).
    root = s.storage_dir / "sessions"
    if root.is_dir():
        limit = cutoff.timestamp()
        for p in root.glob("*/*"):
            try:
                if p.is_file() and p.stat().st_mtime < limit:
                    p.unlink()
                    removed += 1
            except OSError as e:
                log.warning("could not delete expired frame %s: %s", p, e)
    if removed:
        log.info("retention: removed %d camera frames older than %d days", removed, days)
    return removed

