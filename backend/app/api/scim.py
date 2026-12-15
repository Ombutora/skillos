"""SCIM 2.0 user provisioning (RFC 7643/7644), for Okta, Microsoft Entra ID, OneLogin, JumpCloud and others.

Base URL: {public_api_url}/scim/v2. Authenticate with a bearer token created under
Administration > Single sign-on & provisioning. The token decides the organization.

Supported: Users (list with `userName eq` / `externalId eq` filters, get, create, replace,
patch, delete). DELETE deactivates the account and signs it out instead of erasing it,
because assessments and audit records refer to it. Roles come from the `roles` attribute
(value admin, expert or learner); otherwise the SSO default role, else learner.
"""

import re
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.compliance.audit import audit
from app.core.config import get_settings
from app.core.db import get_db
from app.identity.auth import as_utc, revoke_all
from app.identity.crypto import token_hash
from app.models import IdentityProvider, Role, ScimToken, User

router = APIRouter(prefix="/scim/v2", tags=["scim"])

USER_SCHEMA = "urn:ietf:params:scim:schemas:core:2.0:User"
LIST_SCHEMA = "urn:ietf:params:scim:api:messages:2.0:ListResponse"
ERROR_SCHEMA = "urn:ietf:params:scim:api:messages:2.0:Error"
PATCH_SCHEMA = "urn:ietf:params:scim:api:messages:2.0:PatchOp"
MEDIA = "application/scim+json"
MAX_COUNT = 200


class ScimError(Exception):
    def __init__(self, status: int, detail: str, scim_type: str | None = None):
        self.status, self.detail, self.scim_type = status, detail, scim_type


def error_response(e: ScimError) -> JSONResponse:
    body = {"schemas": [ERROR_SCHEMA], "status": str(e.status), "detail": e.detail}
    if e.scim_type:
        body["scimType"] = e.scim_type
    return JSONResponse(body, status_code=e.status, media_type=MEDIA)


def _ok(body: dict, status: int = 200) -> JSONResponse:
    return JSONResponse(body, status_code=status, media_type=MEDIA)


class Caller:
    def __init__(self, token: ScimToken):
        self.token, self.org_id = token, token.org_id


def scim_auth(request: Request, db: Session = Depends(get_db)) -> Caller:
    header = request.headers.get("authorization", "")
    raw = header[7:].strip() if header.lower().startswith("bearer ") else ""
    t = db.scalar(select(ScimToken).where(ScimToken.token_hash == token_hash(raw))) if raw else None
    if t is None or t.revoked_at is not None:
        raise ScimError(401, "invalid or revoked SCIM token")
    now = datetime.now(UTC)
    if t.last_used_at is None or as_utc(t.last_used_at) < now - timedelta(minutes=5):
        t.last_used_at = now
        db.commit()
    return Caller(t)


# ---------- representation ----------

def _location(u: User) -> str:
    return f"{get_settings().public_api_url.rstrip('/')}/scim/v2/Users/{u.id}"


def to_scim(u: User) -> dict:
    parts = u.full_name.split(" ", 1)
    return {
        "schemas": [USER_SCHEMA],
        "id": u.id,
        "externalId": u.external_id,
        "userName": u.email,
        "displayName": u.full_name,
        "name": {"formatted": u.full_name, "givenName": parts[0], "familyName": parts[1] if len(parts) > 1 else ""},
        "emails": [{"value": u.email, "type": "work", "primary": True}],
        "active": u.is_active,
        "roles": [{"value": u.role.value, "primary": True}],
        "meta": {"resourceType": "User", "created": u.created_at.isoformat() if u.created_at else None,
                 "lastModified": u.updated_at.isoformat() if u.updated_at else None, "location": _location(u)},
    }


def _bool(v) -> bool:
    if isinstance(v, str):
        return v.strip().lower() == "true"  # Entra ID sends "True"/"False" strings
    return bool(v)


def _email_of(body: dict) -> str | None:
    name = body.get("userName")
    if isinstance(name, str) and "@" in name:
        return name.strip().lower()
    for e in body.get("emails") or []:
        if isinstance(e, dict) and "@" in str(e.get("value", "")) and (e.get("primary") or len(body["emails"]) == 1):
            return str(e["value"]).strip().lower()
    return None


def _name_of(body: dict, fallback: str) -> str:
    n = body.get("name") or {}
    full = (body.get("displayName") or n.get("formatted")
            or " ".join(filter(None, [n.get("givenName"), n.get("familyName")])))
    return (str(full).strip() or fallback)[:200]


def _role_of(body: dict, default: Role) -> Role:
    for r in body.get("roles") or []:
        v = (r.get("value") if isinstance(r, dict) else r) or ""
        if str(v).lower() in {"admin", "expert", "learner"}:
            return Role(str(v).lower())
    return default


def _default_role(db: Session, org_id: str) -> Role:
    idp = db.scalar(select(IdentityProvider).where(IdentityProvider.org_id == org_id))
    return idp.default_role if idp else Role.LEARNER


def _get(db: Session, caller: Caller, user_id: str) -> User:
    u = db.get(User, user_id)
    if u is None or u.org_id != caller.org_id:
        raise ScimError(404, f"user {user_id} not found")
    return u


def _set_active(db: Session, u: User, active: bool) -> None:
    if u.is_active and not active:
        revoke_all(db, u.id, "deprovisioned")
    u.is_active = active


# ---------- discovery ----------

@router.get("/ServiceProviderConfig")
def service_provider_config():
    return _ok({
        "schemas": ["urn:ietf:params:scim:schemas:core:2.0:ServiceProviderConfig"],
        "patch": {"supported": True}, "bulk": {"supported": False, "maxOperations": 0, "maxPayloadSize": 0},
        "filter": {"supported": True, "maxResults": MAX_COUNT}, "changePassword": {"supported": False},
        "sort": {"supported": False}, "etag": {"supported": False},
        "authenticationSchemes": [{"type": "oauthbearertoken", "name": "Bearer token", "primary": True,
                                   "description": "Token created in SkillOS administration"}],
    })


@router.get("/ResourceTypes")
def resource_types():
    return _ok({"schemas": [LIST_SCHEMA], "totalResults": 1, "Resources": [{
        "schemas": ["urn:ietf:params:scim:schemas:core:2.0:ResourceType"], "id": "User", "name": "User",
        "endpoint": "/Users", "schema": USER_SCHEMA}]})


@router.get("/Schemas")
def schemas():
    return _ok({"schemas": [LIST_SCHEMA], "totalResults": 1, "Resources": [{"id": USER_SCHEMA, "name": "User"}]})


# ---------- users ----------

_FILTER = re.compile(r'^\s*(userName|externalId|emails(?:\.value)?)\s+eq\s+"([^"]*)"\s*$', re.IGNORECASE)


@router.get("/Users")
def list_users(filter: str | None = None, startIndex: int = 1, count: int = 100,  # noqa: N803 (SCIM names)
               caller: Caller = Depends(scim_auth), db: Session = Depends(get_db)):
    q = select(User).where(User.org_id == caller.org_id)
    if filter:
        m = _FILTER.match(filter)
        if not m:
            raise ScimError(400, "only `userName eq`, `externalId eq` and `emails eq` filters are supported",
                            "invalidFilter")
        attr, value = m.group(1).lower(), m.group(2)
        q = q.where(User.external_id == value) if attr == "externalid" else q.where(User.email == value.lower())
    total = db.scalar(select(func.count()).select_from(q.subquery())) or 0
    start, count = max(1, startIndex), max(0, min(count, MAX_COUNT))
    users = db.scalars(q.order_by(User.created_at, User.id).offset(start - 1).limit(count)).all()
    return _ok({"schemas": [LIST_SCHEMA], "totalResults": total, "startIndex": start, "itemsPerPage": len(users),
                "Resources": [to_scim(u) for u in users]})


@router.get("/Users/{user_id}")
def get_user(user_id: str, caller: Caller = Depends(scim_auth), db: Session = Depends(get_db)):
    return _ok(to_scim(_get(db, caller, user_id)))


@router.post("/Users")
async def create_user(request: Request, caller: Caller = Depends(scim_auth), db: Session = Depends(get_db)):
    body = await _json(request)
    email = _email_of(body)
    if not email:
        raise ScimError(400, "userName must be an email address", "invalidValue")
    existing = db.scalar(select(User).where(User.email == email))
    if existing is not None:
        raise ScimError(409, "a user with this userName already exists", "uniqueness")
    u = User(org_id=caller.org_id, email=email, full_name=_name_of(body, email.split("@")[0]), password_hash=None,
             role=_role_of(body, _default_role(db, caller.org_id)), is_active=_bool(body.get("active", True)),
             source="scim", external_id=(str(body["externalId"]) if body.get("externalId") else None))
    db.add(u)
    db.flush()
    audit(db, None, "user.created", "user", u.id, org_id=caller.org_id, via="scim", token=caller.token.name,
          role=u.role.value)
    db.commit()
    return _ok(to_scim(u), 201)


@router.put("/Users/{user_id}")
async def replace_user(user_id: str, request: Request, caller: Caller = Depends(scim_auth),
                       db: Session = Depends(get_db)):
    u = _get(db, caller, user_id)
    body = await _json(request)
    before = to_scim(u)
    email = _email_of(body)
    if email and email != u.email:
        if db.scalar(select(User).where(User.email == email, User.id != u.id)):
            raise ScimError(409, "a user with this userName already exists", "uniqueness")
        u.email = email
    u.full_name = _name_of(body, u.full_name)
    if "externalId" in body:
        u.external_id = str(body["externalId"]) if body["externalId"] else None
    if "roles" in body:
        _change_role(db, u, _role_of(body, u.role))
    if "active" in body:
        _set_active(db, u, _bool(body["active"]))
    _audit_change(db, caller, u, before)
    db.commit()
    return _ok(to_scim(u))


@router.patch("/Users/{user_id}")
async def patch_user(user_id: str, request: Request, caller: Caller = Depends(scim_auth),
                     db: Session = Depends(get_db)):
    u = _get(db, caller, user_id)
    body = await _json(request)
    before = to_scim(u)
    ops = body.get("Operations")
    if not isinstance(ops, list):
        raise ScimError(400, "PatchOp needs an Operations list", "invalidSyntax")
    for op in ops:
        kind = str(op.get("op", "")).lower()
        if kind not in ("add", "replace", "remove"):
            raise ScimError(400, f"unsupported op {op.get('op')!r}", "invalidSyntax")
        path, value = op.get("path"), op.get("value")
        if path is None:
            if not isinstance(value, dict):
                raise ScimError(400, "an op without a path needs an object value", "invalidValue")
            for k, v in value.items():
                _apply(db, u, k, v, kind)
        else:
            _apply(db, u, str(path), value, kind)
    _audit_change(db, caller, u, before)
    db.commit()
    return _ok(to_scim(u))


@router.delete("/Users/{user_id}", status_code=204)
def delete_user(user_id: str, caller: Caller = Depends(scim_auth), db: Session = Depends(get_db)):
    u = _get(db, caller, user_id)
    _set_active(db, u, False)
    audit(db, None, "user.deactivated", "user", u.id, org_id=caller.org_id, via="scim", token=caller.token.name)
    db.commit()


# ---------- helpers ----------

async def _json(request: Request) -> dict:
    try:
        body = await request.json()
    except ValueError:
        raise ScimError(400, "request body is not valid JSON", "invalidSyntax") from None
    if not isinstance(body, dict):
        raise ScimError(400, "request body must be a JSON object", "invalidSyntax")
    return body


def _change_role(db: Session, u: User, role: Role) -> None:
    if role != u.role:
        u.role = role
        revoke_all(db, u.id, "role_changed")


def _apply(db: Session, u: User, path: str, value, kind: str) -> None:
    p = path.strip()
    pl = p.lower()
    if kind == "remove":
        if pl == "externalid":
            u.external_id = None
        return  # removing names or roles leaves the current value: SkillOS needs one
    if pl == "active":
        _set_active(db, u, _bool(value))
    elif pl in ("username", 'emails[type eq "work"].value', "emails"):
        v = value[0].get("value") if isinstance(value, list) and value and isinstance(value[0], dict) else value
        email = str(v).strip().lower()
        if "@" not in email:
            raise ScimError(400, "userName must be an email address", "invalidValue")
        if db.scalar(select(User).where(User.email == email, User.id != u.id)):
            raise ScimError(409, "a user with this userName already exists", "uniqueness")
        u.email = email
    elif pl in ("displayname", "name.formatted"):
        if str(value).strip():
            u.full_name = str(value).strip()[:200]
    elif pl == "name" and isinstance(value, dict):
        u.full_name = _name_of({"name": value}, u.full_name)
    elif pl in ("name.givenname", "name.familyname"):
        given, _, family = u.full_name.partition(" ")
        given, family = (str(value), family) if pl == "name.givenname" else (given, str(value))
        u.full_name = (" ".join(filter(None, [given.strip(), family.strip()])) or u.full_name)[:200]
    elif pl == "externalid":
        u.external_id = str(value) if value else None
    elif pl == "roles":
        _change_role(db, u, _role_of({"roles": value if isinstance(value, list) else [value]}, u.role))
    # Other attributes (phone numbers, titles, enterprise extension, ...) are accepted and ignored.


def _audit_change(db: Session, caller: Caller, u: User, before: dict) -> None:
    after = to_scim(u)
    keys = ("userName", "displayName", "active", "externalId", "roles")
    changes = {k: [before[k], after[k]] for k in keys if before[k] != after[k]}
    if changes:
        audit(db, None, "user.updated", "user", u.id, org_id=caller.org_id, via="scim", token=caller.token.name,
              changes=changes)
