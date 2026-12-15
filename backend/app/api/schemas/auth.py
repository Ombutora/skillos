from datetime import datetime

from pydantic import BaseModel, EmailStr, Field

from app.api.schemas.common import ORM


class RegisterIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=10, max_length=200)
    full_name: str = Field(min_length=1, max_length=200)
    # Self-registration creates a new organization and makes the user its admin.
    # Experts and learners are then added by that admin (POST /users).
    organization_name: str = Field(min_length=2, max_length=200)


class LoginIn(BaseModel):
    email: EmailStr
    password: str


class RefreshIn(BaseModel):
    refresh_token: str


class TokenOut(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"


class UserOut(ORM):
    id: str
    email: str
    full_name: str
    role: str
    org_id: str
    is_active: bool = True
    source: str = "password"
    last_login_at: datetime | None = None
    created_at: datetime | None = None


class UserCreateIn(BaseModel):
    email: EmailStr
    full_name: str = Field(min_length=1, max_length=200)
    # Optional for organizations that sign in with SSO; such users can't use password sign-in.
    password: str | None = Field(default=None, max_length=200)
    role: str = Field(pattern="^(admin|expert|learner)$")


class UserUpdateIn(BaseModel):
    full_name: str | None = Field(default=None, min_length=1, max_length=200)
    role: str | None = Field(default=None, pattern="^(admin|expert|learner)$")
    is_active: bool | None = None


class PasswordChangeIn(BaseModel):
    current_password: str
    new_password: str = Field(max_length=200)


class AuthSessionOut(ORM):
    id: str
    method: str
    ip: str | None
    user_agent: str | None
    created_at: datetime
    last_used_at: datetime | None
    current: bool = False
