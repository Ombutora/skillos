from collections.abc import Callable

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.identity.auth import AuthError, user_from_access_token
from app.models import Role, User

_bearer = HTTPBearer(auto_error=False)


def current_user(request: Request, creds: HTTPAuthorizationCredentials | None = Depends(_bearer),
                 db: Session = Depends(get_db)) -> User:
    if creds is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "not authenticated")
    try:
        user, sess = user_from_access_token(db, creds.credentials)
    except AuthError as e:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, e.message) from None
    request.state.auth_session_id = sess.id
    request.state.user_id = user.id
    return user


def require(*roles: Role) -> Callable[[User], User]:
    def dep(user: User = Depends(current_user)) -> User:
        if user.role not in roles:
            raise HTTPException(status.HTTP_403_FORBIDDEN, f"requires role: {', '.join(r.value for r in roles)}")
        return user

    return dep


def same_org(obj, user: User):
    """Org isolation: objects from another organization are reported as not found."""
    if obj is None or getattr(obj, "org_id", None) != user.org_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not found")
    return obj
