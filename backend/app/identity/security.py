import uuid
from datetime import UTC, datetime, timedelta

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError

from app.core.config import get_settings

_hasher = PasswordHasher()
# Verified when the account doesn't exist or has no password, so a failed sign-in takes
# the same time either way and doesn't reveal which emails have accounts.
_DUMMY_HASH: str | None = None


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, hashed: str | None) -> bool:
    global _DUMMY_HASH
    if not hashed:
        _DUMMY_HASH = _DUMMY_HASH or _hasher.hash("not-a-real-password")
        hashed, password = _DUMMY_HASH, password + "\0"
        try:
            _hasher.verify(hashed, password)
        except (VerifyMismatchError, InvalidHashError):
            pass
        return False
    try:
        return _hasher.verify(hashed, password)
    except (VerifyMismatchError, InvalidHashError):
        return False


def _token(sub: str, kind: str, ttl: timedelta, extra: dict | None = None, jti: str | None = None) -> str:
    s = get_settings()
    now = datetime.now(UTC)
    payload = {"sub": sub, "type": kind, "iat": now, "exp": now + ttl, "jti": jti or uuid.uuid4().hex}
    payload.update(extra or {})
    return jwt.encode(payload, s.jwt_secret, algorithm=s.jwt_algorithm)


def create_access_token(user_id: str, org_id: str, role: str, session_id: str) -> str:
    s = get_settings()
    return _token(user_id, "access", timedelta(minutes=s.access_token_minutes),
                  {"org": org_id, "role": role, "sid": session_id})


def create_refresh_token(user_id: str, session_id: str, jti: str) -> str:
    return _token(user_id, "refresh", timedelta(days=get_settings().refresh_token_days), {"sid": session_id}, jti)


def create_signed(kind: str, ttl: timedelta, data: dict) -> str:
    """A short-lived signed blob (e.g. SSO login state). Not an auth token: `type` keeps them apart."""
    return _token("-", kind, ttl, data)


def decode_token(token: str, expected_type: str) -> dict:
    s = get_settings()
    payload = jwt.decode(token, s.jwt_secret, algorithms=[s.jwt_algorithm])
    if payload.get("type") != expected_type:
        raise jwt.InvalidTokenError("wrong token type")
    return payload
