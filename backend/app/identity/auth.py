"""Server-side sign-in sessions.

Every access and refresh token names an AuthSession. Checking it on each request means
deactivating a user, changing their role, or signing them out takes effect immediately
instead of when their token expires.
"""

import uuid
from datetime import UTC, datetime, timedelta

import jwt
from sqlalchemy import update
from sqlalchemy.orm import Session

from app.core import context
from app.core.config import get_settings
from app.identity.security import create_access_token, create_refresh_token, decode_token
from app.models import AuthSession, User


class AuthError(Exception):
    def __init__(self, message: str):
        self.message = message


def as_utc(dt: datetime | None) -> datetime | None:
    # SQLite returns naive datetimes; everything here is stored in UTC.
    return dt.replace(tzinfo=UTC) if dt is not None and dt.tzinfo is None else dt


def _issue(user: User, sess: AuthSession) -> dict:
    sess.refresh_jti = uuid.uuid4().hex
    return {
        "access_token": create_access_token(user.id, user.org_id, user.role.value, sess.id),
        "refresh_token": create_refresh_token(user.id, sess.id, sess.refresh_jti),
        "token_type": "bearer",
    }


def start_session(db: Session, user: User, method: str) -> dict:
    """Sign `user` in on a new device. The caller commits."""
    now = datetime.now(UTC)
    sess = AuthSession(id=uuid.uuid4().hex, user_id=user.id, refresh_jti="", method=method,
                       expires_at=now + timedelta(days=get_settings().refresh_token_days),
                       last_used_at=now, ip=context.client_ip.get(),
                       user_agent=(context.user_agent.get() or "")[:300] or None)
    db.add(sess)
    user.last_login_at = now
    return _issue(user, sess)


def _active(db: Session, sid: str | None, user_id: str) -> AuthSession:
    sess = db.get(AuthSession, sid) if sid else None
    if sess is None or sess.user_id != user_id or sess.revoked_at is not None:
        raise AuthError("session has ended, sign in again")
    if as_utc(sess.expires_at) < datetime.now(UTC):
        raise AuthError("session has expired, sign in again")
    return sess


def user_from_access_token(db: Session, token: str) -> tuple[User, AuthSession]:
    try:
        payload = decode_token(token, "access")
    except jwt.PyJWTError:
        raise AuthError("invalid or expired token") from None
    sess = _active(db, payload.get("sid"), payload["sub"])
    user = db.get(User, payload["sub"])
    if user is None or not user.is_active:
        raise AuthError("user not found or inactive")
    return user, sess


def refresh_session(db: Session, refresh_token: str) -> tuple[User, dict]:
    """Rotate the refresh token. Reusing an old one revokes the session. The caller commits."""
    try:
        payload = decode_token(refresh_token, "refresh")
    except jwt.PyJWTError:
        raise AuthError("invalid refresh token") from None
    sess = _active(db, payload.get("sid"), payload["sub"])
    if payload.get("jti") != sess.refresh_jti:
        # Someone presented a refresh token that has already been exchanged: assume it was stolen.
        revoke(sess, "refresh_token_reused")
        db.commit()
        raise AuthError("refresh token was already used; signed out for safety")
    user = db.get(User, payload["sub"])
    if user is None or not user.is_active:
        raise AuthError("user not found or inactive")
    sess.last_used_at = datetime.now(UTC)
    sess.ip = context.client_ip.get() or sess.ip
    return user, _issue(user, sess)


def revoke(sess: AuthSession, reason: str) -> None:
    if sess.revoked_at is None:
        sess.revoked_at = datetime.now(UTC)
        sess.revoked_reason = reason


def revoke_all(db: Session, user_id: str, reason: str) -> int:
    """Sign a user out everywhere. The caller commits."""
    res = db.execute(update(AuthSession)
                     .where(AuthSession.user_id == user_id, AuthSession.revoked_at.is_(None))
                     .values(revoked_at=datetime.now(UTC), revoked_reason=reason))
    return res.rowcount or 0
