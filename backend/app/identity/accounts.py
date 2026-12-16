"""Account rules: password policy, password sign-in with lockout, self-registration and admin changes to people.

Functions here change the database session but never commit; the caller decides when to.
They raise AccountError, which the app turns into `{"detail": message}` with its status."""
import re
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.compliance.audit import audit
from app.core.config import get_settings
from app.identity.auth import as_utc, revoke, revoke_all
from app.identity.security import hash_password, verify_password
from app.models import AuthSession, IdentityProvider, Organization, Role, User


class AccountError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status, self.message = status, message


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
        raise AccountError(422, "password must have " + ", ".join(problems))


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:90] or "org"


def _admins_left(db: Session, org_id: str, excluding: str) -> int:
    return len(db.scalars(select(User.id).where(User.org_id == org_id, User.role == Role.ADMIN,
                                                User.is_active.is_(True), User.id != excluding)).all())


def _require_email_free(db: Session, email: str) -> None:
    if db.scalar(select(User).where(User.email == email.lower())):
        raise AccountError(409, "email already registered")


# ---------- sign-in ----------

def register_organization(db: Session, email: str, password: str, full_name: str, organization_name: str) -> User:
    """Self-registration: a new organization with the person as its admin."""
    if not get_settings().allow_self_registration:
        raise AccountError(403, "self-service sign-up is turned off; ask your administrator for an account")
    check_password_policy(password, email)
    _require_email_free(db, email)
    slug, n = _slug(organization_name), 1
    base = slug
    while db.scalar(select(Organization).where(Organization.slug == slug)):
        n += 1
        slug = f"{base}-{n}"
    org = Organization(name=organization_name.strip(), slug=slug)
    db.add(org)
    db.flush()
    u = User(org_id=org.id, email=email.lower(), full_name=full_name.strip(),
             password_hash=hash_password(password), role=Role.ADMIN, source="password")
    db.add(u)
    db.flush()
    audit(db, u, "org.created", "organization", org.id)
    return u


def authenticate(db: Session, email: str, password: str) -> User:
    """Check a password sign-in, counting failures towards a temporary lockout.

    On failure the failure count is updated before AccountError is raised: commit it."""
    s = get_settings()
    now = datetime.now(UTC)
    u = db.scalar(select(User).where(User.email == email.lower()))
    if u is not None and u.locked_until and as_utc(u.locked_until) > now:
        verify_password(password, None)  # same timing as a normal failure
        raise AccountError(423, "account temporarily locked after repeated failed sign-ins; try again later")
    ok = verify_password(password, u.password_hash if u else None)
    if u is None or not ok or not u.is_active:
        if u is not None and u.is_active:
            u.failed_logins = (u.failed_logins or 0) + 1
            if u.failed_logins >= s.max_failed_logins:
                u.locked_until = now + timedelta(minutes=s.lockout_minutes)
                u.failed_logins = 0
                audit(db, None, "auth.locked", "user", u.id, org_id=u.org_id)
            else:
                audit(db, None, "auth.login_failed", "user", u.id, org_id=u.org_id)
        raise AccountError(401, "invalid email or password")
    idp = db.scalar(select(IdentityProvider).where(IdentityProvider.org_id == u.org_id))
    if idp and idp.enabled and idp.enforce_sso and u.role != Role.ADMIN:
        raise AccountError(403, "your organization requires single sign-on; use 'Sign in with SSO'")
    u.failed_logins, u.locked_until = 0, None
    audit(db, u, "auth.login", method="password")
    return u


def change_password(db: Session, user: User, current_password: str, new_password: str,
                    keep_session_id: str | None) -> None:
    if not verify_password(current_password, user.password_hash):
        raise AccountError(400, "current password is incorrect")
    check_password_policy(new_password, user.email)
    user.password_hash = hash_password(new_password)
    # Other devices may be using a leaked password: sign them out, keep this one.
    for sess in db.scalars(select(AuthSession).where(AuthSession.user_id == user.id,
                                                     AuthSession.revoked_at.is_(None),
                                                     AuthSession.id != keep_session_id)):
        revoke(sess, "password_changed")
    audit(db, user, "auth.password_changed")


# ---------- people (admin) ----------

def create_user(db: Session, admin: User, email: str, full_name: str, password: str | None, role: str) -> User:
    _require_email_free(db, email)
    if password is not None:
        check_password_policy(password, email)
    else:
        idp = db.scalar(select(IdentityProvider).where(IdentityProvider.org_id == admin.org_id))
        if not (idp and idp.enabled):
            raise AccountError(422, "a password is required unless single sign-on is set up")
    u = User(org_id=admin.org_id, email=email.lower(), full_name=full_name.strip(),
             password_hash=hash_password(password) if password else None, role=Role(role), source="password")
    db.add(u)
    db.flush()
    audit(db, admin, "user.created", "user", u.id, role=role)
    return u


def update_user(db: Session, admin: User, u: User, full_name: str | None = None, role: str | None = None,
                is_active: bool | None = None) -> None:
    changes = {}
    if full_name is not None and full_name.strip() != u.full_name:
        changes["full_name"] = [u.full_name, full_name.strip()]
        u.full_name = full_name.strip()
    if role is not None and Role(role) != u.role:
        if u.role == Role.ADMIN and _admins_left(db, u.org_id, u.id) == 0:
            raise AccountError(400, "the organization must keep at least one active admin")
        changes["role"] = [u.role.value, role]
        u.role = Role(role)
        revoke_all(db, u.id, "role_changed")  # tokens carry the role; make them sign in again
    if is_active is not None and is_active != u.is_active:
        if not is_active:
            if u.id == admin.id:
                raise AccountError(400, "cannot deactivate yourself")
            if u.role == Role.ADMIN and _admins_left(db, u.org_id, u.id) == 0:
                raise AccountError(400, "the organization must keep at least one active admin")
            revoke_all(db, u.id, "deactivated")
        changes["is_active"] = [u.is_active, is_active]
        u.is_active = is_active
    if changes:
        audit(db, admin, "user.updated", "user", u.id, changes=changes)


def deactivate_user(db: Session, admin: User, u: User) -> None:
    if u.id == admin.id:
        raise AccountError(400, "cannot deactivate yourself")
    u.is_active = False
    revoke_all(db, u.id, "deactivated")
    audit(db, admin, "user.deactivated", "user", u.id)


def sign_out_everywhere(db: Session, admin: User, u: User) -> None:
    """End every session of a user, e.g. a lost device."""
    n = revoke_all(db, u.id, "signed_out_by_admin")
    audit(db, admin, "user.signed_out", "user", u.id, sessions=n)


def unlock(db: Session, admin: User, u: User) -> None:
    u.locked_until, u.failed_logins = None, 0
    audit(db, admin, "user.unlocked", "user", u.id)
