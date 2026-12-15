import re
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.api.deps import current_user, require, same_org
from app.api.pagination import paginate
from app.api.schemas.auth import (
    AuthSessionOut,
    LoginIn,
    PasswordChangeIn,
    RefreshIn,
    RegisterIn,
    TokenOut,
    UserCreateIn,
    UserOut,
    UserUpdateIn,
)
from app.api.schemas.common import Page
from app.compliance.audit import audit
from app.core.config import get_settings
from app.core.db import get_db
from app.core.ratelimit import limiter
from app.identity.auth import AuthError, as_utc, refresh_session, revoke, revoke_all, start_session
from app.identity.security import hash_password, verify_password
from app.models import AuthSession, IdentityProvider, Organization, Role, User

router = APIRouter(tags=["auth"])


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:90] or "org"


def check_password_policy(password: str, email: str = "") -> None:
    s = get_settings()
    problems = []
    if len(password) < s.password_min_length:
        problems.append(f"at least {s.password_min_length} characters")
    if email and email.split("@")[0].lower() in password.lower() and len(email.split("@")[0]) >= 4:
        problems.append("not containing your email name")
    if len(set(password)) < 5:
        problems.append("more varied characters")
    if problems:
        raise HTTPException(422, "password must have " + ", ".join(problems))


def _admins_left(db: Session, org_id: str, excluding: str) -> int:
    return len(db.scalars(select(User.id).where(User.org_id == org_id, User.role == Role.ADMIN,
                                                User.is_active.is_(True), User.id != excluding)).all())


# ---------- sign-in ----------

@router.post("/auth/register", response_model=TokenOut, status_code=201, dependencies=[Depends(limiter("register", 10))])
def register(body: RegisterIn, db: Session = Depends(get_db)):
    if not get_settings().allow_self_registration:
        raise HTTPException(403, "self-service sign-up is turned off; ask your administrator for an account")
    check_password_policy(body.password, body.email)
    if db.scalar(select(User).where(User.email == body.email.lower())):
        raise HTTPException(409, "email already registered")
    slug, n = _slug(body.organization_name), 1
    base = slug
    while db.scalar(select(Organization).where(Organization.slug == slug)):
        n += 1
        slug = f"{base}-{n}"
    org = Organization(name=body.organization_name.strip(), slug=slug)
    db.add(org)
    db.flush()
    u = User(org_id=org.id, email=body.email.lower(), full_name=body.full_name.strip(),
             password_hash=hash_password(body.password), role=Role.ADMIN, source="password")
    db.add(u)
    db.flush()
    audit(db, u, "org.created", "organization", org.id)
    tokens = start_session(db, u, "password")
    db.commit()
    return tokens


@router.post("/auth/login", response_model=TokenOut, dependencies=[Depends(limiter("login", 20))])
def login(body: LoginIn, db: Session = Depends(get_db)):
    s = get_settings()
    now = datetime.now(UTC)
    u = db.scalar(select(User).where(User.email == body.email.lower()))
    if u is not None and u.locked_until and as_utc(u.locked_until) > now:
        verify_password(body.password, None)  # same timing as a normal failure
        raise HTTPException(423, "account temporarily locked after repeated failed sign-ins; try again later")
    ok = verify_password(body.password, u.password_hash if u else None)
    if u is None or not ok or not u.is_active:
        if u is not None and u.is_active:
            u.failed_logins = (u.failed_logins or 0) + 1
            if u.failed_logins >= s.max_failed_logins:
                u.locked_until = now + timedelta(minutes=s.lockout_minutes)
                u.failed_logins = 0
                audit(db, None, "auth.locked", "user", u.id, org_id=u.org_id)
            else:
                audit(db, None, "auth.login_failed", "user", u.id, org_id=u.org_id)
            db.commit()
        raise HTTPException(401, "invalid email or password")
    idp = db.scalar(select(IdentityProvider).where(IdentityProvider.org_id == u.org_id))
    if idp and idp.enabled and idp.enforce_sso and u.role != Role.ADMIN:
        raise HTTPException(403, "your organization requires single sign-on; use 'Sign in with SSO'")
    u.failed_logins, u.locked_until = 0, None
    audit(db, u, "auth.login", method="password")
    tokens = start_session(db, u, "password")
    db.commit()
    return tokens


@router.post("/auth/refresh", response_model=TokenOut, dependencies=[Depends(limiter("refresh", 60))])
def refresh(body: RefreshIn, db: Session = Depends(get_db)):
    try:
        _, tokens = refresh_session(db, body.refresh_token)
    except AuthError as e:
        raise HTTPException(401, e.message) from None
    db.commit()
    return tokens


@router.post("/auth/logout", status_code=204)
def logout(request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Sign out this device."""
    sess = db.get(AuthSession, request.state.auth_session_id)
    if sess:
        revoke(sess, "logout")
    audit(db, user, "auth.logout")
    db.commit()


@router.post("/auth/logout-all", status_code=204)
def logout_all(user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Sign out every device, this one included."""
    revoke_all(db, user.id, "logout_all")
    audit(db, user, "auth.logout_all")
    db.commit()


@router.get("/auth/me", response_model=UserOut)
def me(user: User = Depends(current_user)):
    return user


@router.post("/auth/password", status_code=204, dependencies=[Depends(limiter("password", 10))])
def change_password(body: PasswordChangeIn, request: Request, user: User = Depends(current_user),
                    db: Session = Depends(get_db)):
    if not verify_password(body.current_password, user.password_hash):
        raise HTTPException(400, "current password is incorrect")
    check_password_policy(body.new_password, user.email)
    user.password_hash = hash_password(body.new_password)
    # Other devices may be using a leaked password: sign them out, keep this one.
    for sess in db.scalars(select(AuthSession).where(AuthSession.user_id == user.id,
                                                     AuthSession.revoked_at.is_(None),
                                                     AuthSession.id != request.state.auth_session_id)):
        revoke(sess, "password_changed")
    audit(db, user, "auth.password_changed")
    db.commit()


@router.get("/auth/sessions", response_model=list[AuthSessionOut])
def my_sessions(request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    now = datetime.now(UTC)
    rows = db.scalars(select(AuthSession).where(AuthSession.user_id == user.id, AuthSession.revoked_at.is_(None))
                      .order_by(AuthSession.last_used_at.desc())).all()
    return [AuthSessionOut.model_validate(r).model_copy(update={"current": r.id == request.state.auth_session_id})
            for r in rows if as_utc(r.expires_at) > now]


@router.delete("/auth/sessions/{session_id}", status_code=204)
def end_session(session_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    sess = db.get(AuthSession, session_id)
    if sess is None or sess.user_id != user.id:
        raise HTTPException(404, "not found")
    revoke(sess, "ended_by_user")
    db.commit()


# ---------- people (admin) ----------

@router.get("/users", response_model=Page[UserOut])
def list_users(role: str | None = None, q: str | None = None, include_inactive: bool = False,
               limit: int = 50, offset: int = 0,
               user: User = Depends(require(Role.ADMIN, Role.EXPERT)), db: Session = Depends(get_db)):
    stmt = select(User).where(User.org_id == user.org_id)
    if role:
        stmt = stmt.where(User.role == Role(role))
    if not include_inactive or user.role != Role.ADMIN:
        stmt = stmt.where(User.is_active.is_(True))
    if q:
        like = f"%{q.strip().lower()}%"
        stmt = stmt.where(or_(User.email.ilike(like), User.full_name.ilike(like)))
    return paginate(db, stmt.order_by(User.created_at, User.id), limit, offset)


@router.post("/users", response_model=UserOut, status_code=201)
def create_user(body: UserCreateIn, admin: User = Depends(require(Role.ADMIN)), db: Session = Depends(get_db)):
    if db.scalar(select(User).where(User.email == body.email.lower())):
        raise HTTPException(409, "email already registered")
    if body.password is not None:
        check_password_policy(body.password, body.email)
    else:
        idp = db.scalar(select(IdentityProvider).where(IdentityProvider.org_id == admin.org_id))
        if not (idp and idp.enabled):
            raise HTTPException(422, "a password is required unless single sign-on is set up")
    u = User(org_id=admin.org_id, email=body.email.lower(), full_name=body.full_name.strip(),
             password_hash=hash_password(body.password) if body.password else None,
             role=Role(body.role), source="password")
    db.add(u)
    db.flush()
    audit(db, admin, "user.created", "user", u.id, role=body.role)
    db.commit()
    return u


@router.patch("/users/{user_id}", response_model=UserOut)
def update_user(user_id: str, body: UserUpdateIn, admin: User = Depends(require(Role.ADMIN)),
                db: Session = Depends(get_db)):
    u = same_org(db.get(User, user_id), admin)
    changes = {}
    if body.full_name is not None and body.full_name.strip() != u.full_name:
        changes["full_name"] = [u.full_name, body.full_name.strip()]
        u.full_name = body.full_name.strip()
    if body.role is not None and Role(body.role) != u.role:
        if u.role == Role.ADMIN and _admins_left(db, u.org_id, u.id) == 0:
            raise HTTPException(400, "the organization must keep at least one active admin")
        changes["role"] = [u.role.value, body.role]
        u.role = Role(body.role)
        revoke_all(db, u.id, "role_changed")  # tokens carry the role; make them sign in again
    if body.is_active is not None and body.is_active != u.is_active:
        if not body.is_active:
            if u.id == admin.id:
                raise HTTPException(400, "cannot deactivate yourself")
            if u.role == Role.ADMIN and _admins_left(db, u.org_id, u.id) == 0:
                raise HTTPException(400, "the organization must keep at least one active admin")
            revoke_all(db, u.id, "deactivated")
        changes["is_active"] = [u.is_active, body.is_active]
        u.is_active = body.is_active
    if changes:
        audit(db, admin, "user.updated", "user", u.id, changes=changes)
    db.commit()
    return u


@router.delete("/users/{user_id}", status_code=204)
def deactivate_user(user_id: str, admin: User = Depends(require(Role.ADMIN)), db: Session = Depends(get_db)):
    u = same_org(db.get(User, user_id), admin)
    if u.id == admin.id:
        raise HTTPException(400, "cannot deactivate yourself")
    u.is_active = False
    revoke_all(db, u.id, "deactivated")
    audit(db, admin, "user.deactivated", "user", u.id)
    db.commit()


@router.post("/users/{user_id}/sign-out", status_code=204)
def sign_out_user(user_id: str, admin: User = Depends(require(Role.ADMIN)), db: Session = Depends(get_db)):
    """End every session of a user, e.g. a lost device."""
    u = same_org(db.get(User, user_id), admin)
    n = revoke_all(db, u.id, "signed_out_by_admin")
    audit(db, admin, "user.signed_out", "user", u.id, sessions=n)
    db.commit()


@router.post("/users/{user_id}/unlock", status_code=204)
def unlock_user(user_id: str, admin: User = Depends(require(Role.ADMIN)), db: Session = Depends(get_db)):
    u = same_org(db.get(User, user_id), admin)
    u.locked_until, u.failed_logins = None, 0
    audit(db, admin, "user.unlocked", "user", u.id)
    db.commit()
