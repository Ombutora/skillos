"""Organization admin settings: SSO identity provider, SCIM tokens, audit log."""
from datetime import datetime

from pydantic import BaseModel, Field

from app.api.schemas.common import ORM


class IdentityProviderIn(BaseModel):
    issuer: str = Field(min_length=8, max_length=500, description="OIDC issuer URL, e.g. https://login.microsoftonline.com/<tenant>/v2.0")
    client_id: str = Field(min_length=1, max_length=300)
    # Leave out on update to keep the stored secret.
    client_secret: str | None = Field(default=None, max_length=1000)
    enabled: bool = True
    enforce_sso: bool = False
    auto_provision: bool = True
    default_role: str = Field(default="learner", pattern="^(admin|expert|learner)$")
    allowed_domains: list[str] = []
    role_mapping: dict = {}


class IdentityProviderOut(ORM):
    issuer: str
    client_id: str
    enabled: bool
    enforce_sso: bool
    auto_provision: bool
    default_role: str
    allowed_domains: list[str]
    role_mapping: dict
    has_client_secret: bool = True
    redirect_uri: str = ""
    login_url: str = ""


class ScimTokenCreateIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)


class ScimTokenOut(ORM):
    id: str
    name: str
    prefix: str
    created_at: datetime
    last_used_at: datetime | None
    revoked_at: datetime | None


class ScimTokenCreatedOut(ScimTokenOut):
    token: str  # shown once


class AuditLogOut(ORM):
    id: str
    created_at: datetime
    actor_id: str | None
    actor_email: str | None = None
    action: str
    target_type: str | None
    target_id: str | None
    details: dict
    ip: str | None
    request_id: str | None
