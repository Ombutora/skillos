from datetime import UTC, datetime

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
from app.core.db import get_db
from app.core.ratelimit import limiter
from app.identity import accounts
from app.identity.accounts import AccountError
from app.identity.auth import AuthError, as_utc, refresh_session, revoke, revoke_all, start_session
from app.models import AuthSession, Role, User

router = APIRouter(tags=["auth"])


# ---------- sign-in ----------

@router.post("/auth/register", response_model=TokenOut, status_code=201, dependencies=[Depends(limiter("register", 10))])
def register(body: RegisterIn, db: Session = Depends(get_db)):
    u = accounts.register_organization(db, body.email, body.password, body.full_name, body.organization_name)
    tokens = start_session(db, u, "password")
    db.commit()
    return tokens


@router.post("/auth/login", response_model=TokenOut, dependencies=[Depends(limiter("login", 20))])
def login(body: LoginIn, db: Session = Depends(get_db)):
    try:
        u = accounts.authenticate(db, body.email, body.password)
    except AccountError:
        db.commit()  # keep the failed-attempt count and lockout
        raise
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
    accounts.change_password(db, user, body.current_password, body.new_password,
                             keep_session_id=request.state.auth_session_id)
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
    u = accounts.create_user(db, admin, body.email, body.full_name, body.password, body.role)
    db.commit()
    return u


@router.patch("/users/{user_id}", response_model=UserOut)
def update_user(user_id: str, body: UserUpdateIn, admin: User = Depends(require(Role.ADMIN)),
                db: Session = Depends(get_db)):
    u = same_org(db.get(User, user_id), admin)
    accounts.update_user(db, admin, u, full_name=body.full_name, role=body.role, is_active=body.is_active)
    db.commit()
    return u


@router.delete("/users/{user_id}", status_code=204)
def deactivate_user(user_id: str, admin: User = Depends(require(Role.ADMIN)), db: Session = Depends(get_db)):
    accounts.deactivate_user(db, admin, same_org(db.get(User, user_id), admin))
    db.commit()


@router.post("/users/{user_id}/sign-out", status_code=204)
def sign_out_user(user_id: str, admin: User = Depends(require(Role.ADMIN)), db: Session = Depends(get_db)):
    """End every session of a user, e.g. a lost device."""
    accounts.sign_out_everywhere(db, admin, same_org(db.get(User, user_id), admin))
    db.commit()


@router.post("/users/{user_id}/unlock", status_code=204)
def unlock_user(user_id: str, admin: User = Depends(require(Role.ADMIN)), db: Session = Depends(get_db)):
    accounts.unlock(db, admin, same_org(db.get(User, user_id), admin))
    db.commit()
