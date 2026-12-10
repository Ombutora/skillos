import enum
from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, Enum, ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db import Base
from app.models.base import IdMixin, TimestampMixin


class Role(str, enum.Enum):
    ADMIN = "admin"
    EXPERT = "expert"
    LEARNER = "learner"


class Organization(IdMixin, TimestampMixin, Base):
    __tablename__ = "organizations"

    name: Mapped[str] = mapped_column(String(200))
    slug: Mapped[str] = mapped_column(String(100), unique=True, index=True)
    # Retention policy for learner recordings, in days. None keeps nothing beyond the session.
    recording_retention_days: Mapped[int | None] = mapped_column(default=30)

    users: Mapped[list["User"]] = relationship(back_populates="organization")
    identity_provider: Mapped["IdentityProvider | None"] = relationship(back_populates="organization", uselist=False)


class User(IdMixin, TimestampMixin, Base):
    __tablename__ = "users"

    org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id"), index=True)
    email: Mapped[str] = mapped_column(String(320), unique=True, index=True)
    full_name: Mapped[str] = mapped_column(String(200))
    # None for people who only sign in through their company's identity provider.
    password_hash: Mapped[str | None] = mapped_column(String(300))
    role: Mapped[Role] = mapped_column(Enum(Role, native_enum=False, length=20))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

    # Where the account came from: "password" (created in SkillOS), "sso" (first SSO sign-in) or "scim".
    source: Mapped[str] = mapped_column(String(20), default="password", server_default="password")
    # The identity provider's id for this person: the OIDC `sub`, or the SCIM externalId.
    external_id: Mapped[str | None] = mapped_column(String(255), index=True)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    failed_logins: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    organization: Mapped[Organization] = relationship(back_populates="users")


class AuthSession(IdMixin, TimestampMixin, Base):
    """One signed-in device. Access and refresh tokens name it, so revoking it signs that device out.

    Refresh tokens rotate: each refresh issues a new one and records its id here. Presenting an
    older refresh token means it was copied, so the whole session is revoked."""

    __tablename__ = "auth_sessions"

    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    refresh_jti: Mapped[str] = mapped_column(String(32))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_reason: Mapped[str | None] = mapped_column(String(50))
    method: Mapped[str] = mapped_column(String(20), default="password")  # password | sso
    ip: Mapped[str | None] = mapped_column(String(64))
    user_agent: Mapped[str | None] = mapped_column(String(300))


class IdentityProvider(IdMixin, TimestampMixin, Base):
    """An organization's OpenID Connect identity provider (Microsoft Entra ID, Okta, Google, Auth0, ...)."""

    __tablename__ = "identity_providers"

    org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id"), unique=True, index=True)
    issuer: Mapped[str] = mapped_column(String(500))
    client_id: Mapped[str] = mapped_column(String(300))
    # Encrypted at rest (see app.core.crypto).
    client_secret_enc: Mapped[str] = mapped_column(String(2000))
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    # When on, only admins may still sign in with a password (a break-glass path if the IdP is down).
    enforce_sso: Mapped[bool] = mapped_column(Boolean, default=False)
    # Create a SkillOS account on first SSO sign-in. Off means accounts must exist (e.g. via SCIM).
    auto_provision: Mapped[bool] = mapped_column(Boolean, default=True)
    default_role: Mapped[Role] = mapped_column(Enum(Role, native_enum=False, length=20), default=Role.LEARNER)
    # Email domains allowed to sign in through this provider, e.g. ["acme.com"]. Empty allows any.
    allowed_domains: Mapped[list] = mapped_column(JSON, default=list)
    # Optional mapping from a claim in the ID token to SkillOS roles, e.g.
    # {"claim": "groups", "admin": ["skillos-admins"], "expert": ["skillos-instructors"]}.
    role_mapping: Mapped[dict] = mapped_column(JSON, default=dict)

    organization: Mapped[Organization] = relationship(back_populates="identity_provider")


class SsoLoginCode(IdMixin, TimestampMixin, Base):
    """Single-use code handed to the web app after an SSO sign-in, exchanged for tokens.

    Keeps tokens out of URLs (and so out of browser history and proxy logs)."""

    __tablename__ = "sso_login_codes"

    code_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ScimToken(IdMixin, TimestampMixin, Base):
    """Bearer token an identity provider uses to provision users over SCIM 2.0. Only a hash is stored."""

    __tablename__ = "scim_tokens"

    org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id"), index=True)
    name: Mapped[str] = mapped_column(String(100))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    prefix: Mapped[str] = mapped_column(String(16))  # shown in the UI so admins can tell tokens apart
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AuditLog(IdMixin, TimestampMixin, Base):
    __tablename__ = "audit_logs"
    __table_args__ = (Index("ix_audit_logs_org_created", "org_id", "created_at"),)

    org_id: Mapped[str | None] = mapped_column(ForeignKey("organizations.id"), index=True)
    actor_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    action: Mapped[str] = mapped_column(String(100), index=True)
    target_type: Mapped[str | None] = mapped_column(String(50))
    target_id: Mapped[str | None] = mapped_column(String(32))
    details: Mapped[dict] = mapped_column(JSON, default=dict)
    ip: Mapped[str | None] = mapped_column(String(64))
    request_id: Mapped[str | None] = mapped_column(String(64))


class AICallLog(IdMixin, TimestampMixin, Base):
    __tablename__ = "ai_call_logs"

    org_id: Mapped[str | None] = mapped_column(ForeignKey("organizations.id"), index=True)
    purpose: Mapped[str] = mapped_column(String(50))  # extraction | observation | instruction | report
    model: Mapped[str | None] = mapped_column(String(100))
    status: Mapped[str] = mapped_column(String(20))  # ok | error | invalid_output | not_configured
    latency_ms: Mapped[int | None]
    request_summary: Mapped[dict] = mapped_column(JSON, default=dict)
    response_summary: Mapped[dict] = mapped_column(JSON, default=dict)
    error: Mapped[str | None] = mapped_column(String(2000))
