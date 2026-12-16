from pydantic import BaseModel, Field


class SsoExchangeIn(BaseModel):
    code: str = Field(min_length=10, max_length=200)


class SsoDiscoverOut(BaseModel):
    organization: str
    slug: str
    sso_enabled: bool
    enforce_sso: bool
    login_url: str | None
