"""Organization administration: single sign-on, SCIM provisioning tokens, and the audit log."""

import csv
import io
import json
from collections.abc import Iterator
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import require
from app.api.pagination import paginate
from app.api.schemas.admin import (
    AuditLogOut,
    IdentityProviderIn,
    IdentityProviderOut,
    ScimTokenCreateIn,
    ScimTokenCreatedOut,
    ScimTokenOut,
)
from app.api.schemas.common import Page
from app.api.v1.sso import login_url
from app.compliance.audit import audit
from app.core.db import SessionLocal, get_db
from app.identity import oidc
from app.identity.crypto import encrypt, new_secret, token_hash
from app.models import AuditLog, IdentityProvider, Role, ScimToken, User

router = APIRouter(tags=["admin"])
admin_only = require(Role.ADMIN)


# ---------- single sign-on ----------

def _idp_out(idp: IdentityProvider, slug: str) -> IdentityProviderOut:
    return IdentityProviderOut(issuer=idp.issuer, client_id=idp.client_id, enabled=idp.enabled,
                               enforce_sso=idp.enforce_sso, auto_provision=idp.auto_provision,
                               default_role=idp.default_role.value, allowed_domains=idp.allowed_domains or [],
                               role_mapping=idp.role_mapping or {}, has_client_secret=bool(idp.client_secret_enc),
                               redirect_uri=oidc.redirect_uri(), login_url=login_url(slug))


@router.get("/org/sso", response_model=IdentityProviderOut | None)
def get_sso(admin: User = Depends(admin_only), db: Session = Depends(get_db)):
    idp = db.scalar(select(IdentityProvider).where(IdentityProvider.org_id == admin.org_id))
    return _idp_out(idp, admin.organization.slug) if idp else None


@router.put("/org/sso", response_model=IdentityProviderOut)
def put_sso(body: IdentityProviderIn, test: bool = True, admin: User = Depends(admin_only),
            db: Session = Depends(get_db)):
    """Create or update the organization's OIDC provider.

    With test=true (the default) the issuer's discovery document is fetched first, so a typo
    is caught here instead of at the first sign-in."""
    issuer = body.issuer.strip().rstrip("/")
    if not issuer.startswith("https://") and not issuer.startswith("http://localhost"):
        raise HTTPException(422, "issuer must be an https:// URL")
    domains = sorted({d.strip().lower().lstrip("@") for d in body.allowed_domains if d.strip()})
    if body.enforce_sso and not domains:
        raise HTTPException(422, "list your email domains before requiring single sign-on")
    if body.role_mapping and not isinstance(body.role_mapping.get("claim"), str):
        raise HTTPException(422, "role_mapping needs a 'claim' naming the ID token claim to read")
    if test:
        try:
            oidc.discovery(issuer)
        except oidc.OidcError as e:
            raise HTTPException(422, f"could not use that issuer: {e}") from None

    idp = db.scalar(select(IdentityProvider).where(IdentityProvider.org_id == admin.org_id))
    created = idp is None
    if created:
        if not body.client_secret:
            raise HTTPException(422, "client_secret is required")
        idp = IdentityProvider(org_id=admin.org_id)
        db.add(idp)
    idp.issuer, idp.client_id = issuer, body.client_id.strip()
    if body.client_secret:
        idp.client_secret_enc = encrypt(body.client_secret)
    idp.enabled, idp.enforce_sso, idp.auto_provision = body.enabled, body.enforce_sso, body.auto_provision
    idp.default_role, idp.allowed_domains, idp.role_mapping = Role(body.default_role), domains, body.role_mapping
    audit(db, admin, "sso.configured" if created else "sso.updated", "organization", admin.org_id,
          issuer=issuer, enabled=body.enabled, enforce_sso=body.enforce_sso, domains=domains,
          secret_changed=bool(body.client_secret))
    db.commit()
    return _idp_out(idp, admin.organization.slug)


@router.delete("/org/sso", status_code=204)
def delete_sso(admin: User = Depends(admin_only), db: Session = Depends(get_db)):
    idp = db.scalar(select(IdentityProvider).where(IdentityProvider.org_id == admin.org_id))
    if idp:
        db.delete(idp)
        audit(db, admin, "sso.removed", "organization", admin.org_id)
        db.commit()


# ---------- SCIM tokens ----------

@router.get("/org/scim-tokens", response_model=list[ScimTokenOut])
def list_scim_tokens(admin: User = Depends(admin_only), db: Session = Depends(get_db)):
    return db.scalars(select(ScimToken).where(ScimToken.org_id == admin.org_id)
                      .order_by(ScimToken.created_at.desc())).all()


@router.post("/org/scim-tokens", response_model=ScimTokenCreatedOut, status_code=201)
def create_scim_token(body: ScimTokenCreateIn, admin: User = Depends(admin_only), db: Session = Depends(get_db)):
    raw = new_secret("scim_")
    t = ScimToken(org_id=admin.org_id, name=body.name.strip(), token_hash=token_hash(raw), prefix=raw[:12],
                  created_by=admin.id)
    db.add(t)
    db.flush()
    audit(db, admin, "scim.token_created", "scim_token", t.id, name=t.name)
    db.commit()
    return ScimTokenCreatedOut(**ScimTokenOut.model_validate(t).model_dump(), token=raw)


@router.delete("/org/scim-tokens/{token_id}", status_code=204)
def revoke_scim_token(token_id: str, admin: User = Depends(admin_only), db: Session = Depends(get_db)):
    t = db.get(ScimToken, token_id)
    if t is None or t.org_id != admin.org_id:
        raise HTTPException(404, "not found")
    if t.revoked_at is None:
        t.revoked_at = datetime.now(UTC)
        audit(db, admin, "scim.token_revoked", "scim_token", t.id, name=t.name)
        db.commit()


# ---------- audit log ----------

def _audit_query(org_id: str, action: str | None, actor_id: str | None, target_id: str | None,
                 since: datetime | None, until: datetime | None):
    q = select(AuditLog, User.email).outerjoin(User, User.id == AuditLog.actor_id).where(AuditLog.org_id == org_id)
    if action:
        # "auth." matches every sign-in event; "user.created" matches exactly.
        q = q.where(AuditLog.action.startswith(action) if action.endswith(".") else AuditLog.action == action)
    if actor_id:
        q = q.where(AuditLog.actor_id == actor_id)
    if target_id:
        q = q.where(AuditLog.target_id == target_id)
    if since:
        q = q.where(AuditLog.created_at >= since)
    if until:
        q = q.where(AuditLog.created_at < until)
    return q.order_by(AuditLog.created_at.desc(), AuditLog.id.desc())


def _row_out(log: AuditLog, email: str | None) -> AuditLogOut:
    return AuditLogOut.model_validate(log).model_copy(update={"actor_email": email})


@router.get("/audit-logs", response_model=Page[AuditLogOut])
def list_audit_logs(action: str | None = None, actor_id: str | None = None, target_id: str | None = None,
                    since: datetime | None = None, until: datetime | None = None, limit: int = 50, offset: int = 0,
                    admin: User = Depends(admin_only), db: Session = Depends(get_db)):
    page = paginate(db, _audit_query(admin.org_id, action, actor_id, target_id, since, until), limit, offset,
                    scalars=False)
    page.items = [_row_out(log, email) for log, email in page.items]
    return page


@router.get("/audit-logs/export")
def export_audit_logs(format: str = "csv", action: str | None = None, actor_id: str | None = None,
                      target_id: str | None = None, since: datetime | None = None, until: datetime | None = None,
                      admin: User = Depends(admin_only), db: Session = Depends(get_db)):
    """Stream the audit log as CSV or JSON Lines, for a SIEM or an auditor. Not paginated."""
    if format not in ("csv", "jsonl"):
        raise HTTPException(422, "format must be csv or jsonl")
    q = _audit_query(admin.org_id, action, actor_id, target_id, since, until).execution_options(yield_per=500)
    audit(db, admin, "audit.exported", format=format, filter_action=action, since=str(since or ""),
          until=str(until or ""))
    db.commit()
    fields = ["created_at", "action", "actor_id", "actor_email", "target_type", "target_id", "ip", "request_id",
              "details"]

    def generate() -> Iterator[str]:
        # Its own session: the request's session is closed before the body finishes streaming.
        with SessionLocal() as stream_db:
            yield from _rows_out(stream_db.execute(q))

    def _rows_out(rows) -> Iterator[str]:
        if format == "csv":
            buf = io.StringIO()
            w = csv.writer(buf)
            w.writerow(fields)
            for log, email in rows:
                w.writerow([log.created_at.isoformat(), log.action, log.actor_id or "", email or "",
                            log.target_type or "", log.target_id or "", log.ip or "", log.request_id or "",
                            json.dumps(log.details, default=str)])
                if buf.tell() > 64_000:
                    yield buf.getvalue()
                    buf.seek(0)
                    buf.truncate()
            yield buf.getvalue()
        else:
            for log, email in rows:
                yield json.dumps(_row_out(log, email).model_dump(mode="json")) + "\n"

    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    media = "text/csv" if format == "csv" else "application/x-ndjson"
    return StreamingResponse(generate(), media_type=media,
                             headers={"Content-Disposition": f'attachment; filename="skillos-audit-{stamp}.{format}"'})
