"""Retention for camera frames uploaded as session evidence.

Frames are kept only as long as `evidence_frame_retention_days` allows. The verdicts,
observations and scores derived from them stay; only the image files are removed and
`ActionObservation.frame_path` is cleared, so nothing points at a deleted file.
"""

import asyncio
import logging
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import SessionLocal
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



def purge_expired_records(db: Session, now: datetime | None = None) -> dict:
    """Delete old audit entries (if a retention is set), finished sign-in sessions and used SSO codes."""
    from sqlalchemy import delete, or_

    from app.models import AuditLog, AuthSession, SsoLoginCode

    s = get_settings()
    now = now or datetime.now(UTC)
    out = {}
    if s.audit_retention_days > 0:
        out["audit_logs"] = db.execute(delete(AuditLog).where(
            AuditLog.created_at < now - timedelta(days=s.audit_retention_days))).rowcount
    # Ended sessions are kept a month so admins can still see recent sign-outs.
    out["auth_sessions"] = db.execute(delete(AuthSession).where(or_(
        AuthSession.expires_at < now - timedelta(days=30),
        AuthSession.revoked_at < now - timedelta(days=30)))).rowcount
    out["sso_codes"] = db.execute(delete(SsoLoginCode).where(SsoLoginCode.expires_at < now - timedelta(hours=1))).rowcount
    db.commit()
    if any(out.values()):
        log.info("retention: removed %s", out)
    return out


PURGE_INTERVAL_S = 6 * 3600


def purge_once() -> None:
    with SessionLocal() as db:
        purge_expired_frames(db)
        purge_expired_records(db)


async def purge_periodically() -> None:
    """Apply retention policies at startup and then every few hours. Runs for the life of the API process.

    Safe with several replicas: every step is an idempotent delete."""
    while True:
        try:
            await asyncio.to_thread(purge_once)
        except Exception:
            log.exception("retention purge failed")
        await asyncio.sleep(PURGE_INTERVAL_S)
