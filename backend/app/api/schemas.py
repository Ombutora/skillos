from datetime import datetime
from typing import Generic, TypeVar

from pydantic import BaseModel, ConfigDict, EmailStr, Field

T = TypeVar("T")


class Page(BaseModel, Generic[T]):
    items: list[T]
    total: int
    limit: int
    offset: int


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ---------- auth ----------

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


# ---------- enterprise: SSO, SCIM, audit ----------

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


class SsoExchangeIn(BaseModel):
    code: str = Field(min_length=10, max_length=200)


class SsoDiscoverOut(BaseModel):
    organization: str
    slug: str
    sso_enabled: bool
    enforce_sso: bool
    login_url: str | None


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


# ---------- skills ----------

class SkillCreateIn(BaseModel):
    graph: dict
    change_note: str = ""


class SkillUpdateIn(BaseModel):
    graph: dict
    change_note: str = ""


class PublishIn(BaseModel):
    acknowledged_warnings: list[str] = []  # warning codes (code:step_id) the expert has reviewed
    comment: str = ""


class SkillOut(ORM):
    id: str
    slug: str
    title: str
    summary: str
    domain: str
    difficulty: str
    published_version_id: str | None
    created_at: datetime


class VersionOut(ORM):
    id: str
    version_number: int
    status: str
    graph: dict
    validation_report: dict
    source_video_id: str | None
    approved_by: str | None
    approved_at: datetime | None
    change_note: str
    created_at: datetime


class SkillDetailOut(SkillOut):
    versions: list[VersionOut]


# ---------- videos / jobs ----------

class VideoOut(ORM):
    id: str
    title: str
    original_filename: str
    content_type: str
    size_bytes: int
    duration_s: float | None
    metadata_: dict = Field(serialization_alias="metadata")
    created_at: datetime


class JobOut(ORM):
    id: str
    video_id: str
    kind: str
    status: str
    stage: str
    progress: float
    result: dict
    error: str | None
    created_at: datetime


# ---------- sessions ----------

class SessionCreateIn(BaseModel):
    skill_id: str
    mode: str = Field(default="guided", pattern="^(guided|assessment)$")


class AcknowledgeIn(BaseModel):
    safety_briefing_ack: bool
    recording_consent: bool


class EvidenceIn(BaseModel):
    step_id: str
    items: list[dict] = Field(min_length=1, max_length=10)


class AssistIn(BaseModel):
    question: str = Field(min_length=1, max_length=1000)


class SignoffIn(BaseModel):
    approved: bool
    comment: str = Field(default="", max_length=2000)


class EscalateIn(BaseModel):
    reason: str = Field(default="learner requested instructor", max_length=500)


class SessionOut(ORM):
    id: str
    skill_id: str
    version_id: str
    learner_id: str
    mode: str
    state: str
    current_step: str | None
    path: list
    verified_steps: list
    recording_consent: bool
    assistance_count: int
    started_at: datetime | None
    completed_at: datetime | None
    created_at: datetime


class ValidationOut(ORM):
    id: str
    step_key: str
    verdict: str
    confidence: float | None
    method_results: list
    message: str
    detected_mistake_id: str | None
    safety_violation: bool
    created_at: datetime


class EvidenceResultOut(BaseModel):
    validation: ValidationOut
    session: SessionOut
    next_action: str | None
    detections: list[dict] | None = None  # detector hints (observe endpoint only)
    observations: list[dict] | None = None  # observation-agent output (observe endpoint only)


class ReportOut(ORM):
    id: str
    session_id: str
    learner_id: str
    skill_id: str
    version_id: str
    mode: str
    metrics: dict
    session_level: str
    rule_trace: list
    narrative: str
    created_at: datetime


class CompetencyOut(ORM):
    skill_id: str
    level: str
    attempts: int
    completions: int
    evidence: dict
    updated_at: datetime
