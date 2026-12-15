"""Single sign-on: the browser-facing OIDC endpoints.

1. The web app sends the browser to GET /auth/sso/{org}/start.
2. That redirects to the identity provider; the user signs in there.
3. The provider redirects back to GET /auth/sso/callback, which verifies the result,
   finds or creates the SkillOS account and redirects to the web app with a single-use code.
4. The web app swaps that code for tokens with POST /auth/sso/exchange.

Tokens never appear in a URL.
"""

import secrets
from datetime import UTC, datetime, timedelta
from urllib.parse import quote, urlencode

import jwt
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.schemas.auth import TokenOut
from app.api.schemas.sso import SsoDiscoverOut, SsoExchangeIn
from app.compliance.audit import audit
from app.core.config import get_settings
from app.core.db import get_db
from app.core.ratelimit import limiter
from app.identity import oidc
from app.identity.auth import as_utc, start_session
from app.identity.crypto import decrypt, token_hash
from app.identity.security import create_signed, decode_token
from app.models import IdentityProvider, Organization, Role, SsoLoginCode, User

router = APIRouter(prefix="/auth/sso", tags=["sso"])

COOKIE = "skillos_sso"
COOKIE_PATH = "/api/v1/auth/sso"
STATE_TTL = timedelta(minutes=10)
CODE_TTL = timedelta(seconds=60)


def login_url(slug: str) -> str:
    return f"/api/v1/auth/sso/{slug}/start"


def _web(path: str, **params) -> str:
    base = get_settings().public_web_url.rstrip("/")
    return f"{base}{path}" + (("?" + urlencode(params)) if params else "")


def _fail(message: str) -> RedirectResponse:
    r = RedirectResponse(_web("/login", sso_error=message), status_code=302)
    r.delete_cookie(COOKIE, path=COOKIE_PATH)
    return r


def _idp_for(db: Session, slug: str) -> tuple[Organization, IdentityProvider]:
    org = db.scalar(select(Organization).where(Organization.slug == slug))
    idp = org.identity_provider if org else None
    if not org or not idp or not idp.enabled:
        raise HTTPException(404, "single sign-on is not set up for this organization")
    return org, idp


def _org_for_email(db: Session, email: str) -> Organization | None:
    domain = email.rsplit("@", 1)[-1].lower()
    for idp in db.scalars(select(IdentityProvider).where(IdentityProvider.enabled.is_(True))):
        if domain in [d.lower() for d in idp.allowed_domains or []]:
            return idp.organization
    return None


@router.get("/discover", response_model=SsoDiscoverOut, dependencies=[Depends(limiter("sso_discover", 30))])
def discover(org: str | None = None, email: str | None = None, db: Session = Depends(get_db)):
    """Find the SSO sign-in for an organization slug, or for a work email's domain."""
    o = None
    if org:
        o = db.scalar(select(Organization).where(Organization.slug == org.strip().lower()))
    elif email and "@" in email:
        o = _org_for_email(db, email)
    if o is None:
        raise HTTPException(404, "no organization with single sign-on found")
    idp = o.identity_provider
    on = bool(idp and idp.enabled)
    return SsoDiscoverOut(organization=o.name, slug=o.slug, sso_enabled=on,
                          enforce_sso=bool(on and idp.enforce_sso), login_url=login_url(o.slug) if on else None)


@router.get("/{slug}/start", dependencies=[Depends(limiter("sso_start", 30))])
def start(slug: str, login_hint: str | None = None, next: str = "/", db: Session = Depends(get_db)):
    try:
        _, idp = _idp_for(db, slug)
        req = oidc.authorization_request(idp.issuer, idp.client_id, login_hint)
    except HTTPException as e:
        return _fail(str(e.detail))
    except oidc.OidcError as e:
        return _fail(str(e))
    safe_next = next if next.startswith("/") and not next.startswith("//") else "/"
    state_blob = create_signed("sso_state", STATE_TTL, {"org": slug, "state": req.state, "nonce": req.nonce,
                                                        "cv": req.code_verifier, "next": safe_next})
    r = RedirectResponse(req.url, status_code=302)
    r.set_cookie(COOKIE, state_blob, max_age=int(STATE_TTL.total_seconds()), path=COOKIE_PATH, httponly=True,
                 secure=get_settings().public_api_url.startswith("https://"), samesite="lax")
    return r


@router.get("/callback")
def callback(request: Request, code: str | None = None, state: str | None = None, error: str | None = None,
             error_description: str | None = None, db: Session = Depends(get_db)):
    if error:
        return _fail(f"your identity provider declined the sign-in: {error_description or error}")
    try:
        st = decode_token(request.cookies.get(COOKIE, ""), "sso_state")
    except jwt.PyJWTError:
        return _fail("the sign-in took too long or was started in another browser; please try again")
    if not code or not state or not secrets.compare_digest(state, st["state"]):
        return _fail("the sign-in response did not match this browser; please try again")
    try:
        org, idp = _idp_for(db, st["org"])
    except HTTPException as e:
        return _fail(str(e.detail))
    try:
        claims = oidc.exchange_code(idp.issuer, idp.client_id, decrypt(idp.client_secret_enc), code, st["cv"],
                                    st["nonce"])
    except (oidc.OidcError, ValueError) as e:
        audit(db, None, "sso.failed", "organization", org.id, org_id=org.id, reason=str(e)[:300])
        db.commit()
        return _fail("single sign-on failed; ask your administrator to check the SSO settings")

    try:
        user = _resolve_user(db, org, idp, claims)
    except _Refused as e:
        audit(db, None, "sso.refused", org_id=org.id, reason=e.reason, claims=oidc.describe(claims))
        db.commit()
        return _fail(e.message)

    raw = secrets.token_urlsafe(32)
    db.add(SsoLoginCode(code_hash=token_hash(raw), user_id=user.id, expires_at=datetime.now(UTC) + CODE_TTL))
    audit(db, user, "auth.login", method="sso")
    db.commit()
    r = RedirectResponse(_web("/sso/callback") + f"#code={quote(raw)}&next={quote(st['next'])}", status_code=302)
    r.delete_cookie(COOKIE, path=COOKIE_PATH)
    return r


class _Refused(Exception):
    def __init__(self, reason: str, message: str):
        self.reason, self.message = reason, message


def _resolve_user(db: Session, org: Organization, idp: IdentityProvider, claims: dict) -> User:
    email = oidc.email_from_claims(claims)
    if not email:
        raise _Refused("no_email", "your identity provider did not share a verified email address")
    domains = [d.lower() for d in idp.allowed_domains or []]
    if domains and email.rsplit("@", 1)[-1] not in domains:
        raise _Refused("domain_not_allowed", "this email domain is not allowed to sign in to this organization")
    sub = str(claims["sub"])
    user = db.scalar(select(User).where(User.org_id == org.id, User.external_id == sub, User.source == "sso"))
    user = user or db.scalar(select(User).where(User.email == email))
    if user is not None and user.org_id != org.id:
        raise _Refused("email_in_other_org", "this email already belongs to a different SkillOS organization")
    mapped = oidc.role_from_claims(claims, idp.role_mapping or {}, idp.default_role.value)
    name = (claims.get("name") or " ".join(filter(None, [claims.get("given_name"), claims.get("family_name")]))
            or email.split("@")[0])[:200]
    if user is None:
        if not idp.auto_provision:
            raise _Refused("not_provisioned", "you don't have a SkillOS account yet; ask your administrator")
        user = User(org_id=org.id, email=email, full_name=name, password_hash=None, role=Role(mapped),
                    source="sso", external_id=sub)
        db.add(user)
        db.flush()
        audit(db, None, "user.created", "user", user.id, org_id=org.id, via="sso", role=mapped)
        return user
    if not user.is_active:
        raise _Refused("inactive", "your SkillOS account has been deactivated")
    if (idp.role_mapping or {}).get("claim") and user.role.value != mapped:
        audit(db, None, "user.updated", "user", user.id, org_id=org.id, via="sso",
              changes={"role": [user.role.value, mapped]})
        user.role = Role(mapped)
    if user.external_id is None:
        user.external_id = sub
    return user


@router.post("/exchange", response_model=TokenOut, dependencies=[Depends(limiter("sso_exchange", 30))])
def exchange(body: SsoExchangeIn, db: Session = Depends(get_db)):
    row = db.scalar(select(SsoLoginCode).where(SsoLoginCode.code_hash == token_hash(body.code)))
    now = datetime.now(UTC)
    if row is None or row.used_at is not None or as_utc(row.expires_at) < now:
        raise HTTPException(401, "sign-in code is invalid or has expired; sign in again")
    row.used_at = now
    user = db.get(User, row.user_id)
    if user is None or not user.is_active:
        raise HTTPException(401, "user not found or inactive")
    tokens = start_session(db, user, "sso")
    db.commit()
    return tokens
