import enum
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import Boolean, DateTime, Enum, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db import Base
from app.models.base import IdMixin, TimestampMixin

if TYPE_CHECKING:
    from app.models.identity import IdentityProvider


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
