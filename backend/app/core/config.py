from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

VERSION = "0.2.0"
DEV_JWT_SECRET = "change-me-in-production-dev-only-secret-0000"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="SKILLOS_", extra="ignore")

    env: str = "development"
    database_url: str = "sqlite:///./skillos.db"
    redis_url: str | None = None

    # Database connection pool (ignored for SQLite). Size it so that
    # replicas * workers * (pool_size + max_overflow) stays below Postgres max_connections.
    db_pool_size: int = 10
    db_max_overflow: int = 20
    db_pool_timeout_s: int = 30
    db_pool_recycle_s: int = 1800
    # Create tables on startup. Convenient locally; production runs `alembic upgrade head` instead.
    auto_create_schema: bool = True

    jwt_secret: str = DEV_JWT_SECRET
    jwt_algorithm: str = "HS256"
    access_token_minutes: int = 30
    refresh_token_days: int = 7
    # Key for secrets stored in the database (SSO client secrets). Generate with
    # `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`.
    # If unset, a key is derived from the JWT secret, so rotating that secret also requires
    # re-entering SSO client secrets.
    encryption_key: str | None = None

    # Password sign-in hardening.
    password_min_length: int = 12
    max_failed_logins: int = 5
    lockout_minutes: int = 15

    # Public URLs, used for SSO redirects and CORS.
    public_api_url: str = "http://localhost:8000"
    public_web_url: str = "http://localhost:5173"
    # Extra origins allowed to call the API from a browser (comma separated). public_web_url is always allowed.
    cors_origins: str = ""
    # Self-service sign-up creates a new organization. Turn off for a single-company deployment.
    allow_self_registration: bool = True

    # Logging: "json" for log aggregators (Datadog, Splunk, ELK, CloudWatch), "text" for local work.
    log_format: str = "text"
    log_level: str = "INFO"
    # Expose Prometheus metrics at /metrics. Keep it off the public internet (network policy or ingress rule).
    metrics_enabled: bool = True

    storage_dir: Path = Path("./storage")
    max_upload_mb: int = 500
    allowed_video_types: tuple[str, ...] = ("video/mp4", "video/quicktime", "video/webm")
    max_evidence_image_mb: int = 8
    # Camera frames uploaded as session evidence are deleted after this many days (0 = keep forever).
    # Verdicts and scores derived from them are kept.
    evidence_frame_retention_days: int = 30
    # Audit log entries older than this are deleted (0 = keep forever).
    audit_retention_days: int = 0

    # OpenAI. Read with or without the SKILLOS_ prefix, from the environment or .env, so the standard names work.
    openai_api_key: str | None = Field(default=None, validation_alias=AliasChoices("SKILLOS_OPENAI_API_KEY", "OPENAI_API_KEY"))
    openai_model: str | None = Field(default=None, validation_alias=AliasChoices("SKILLOS_OPENAI_MODEL", "OPENAI_MODEL"))
    openai_transcription_model: str | None = Field(default=None, validation_alias=AliasChoices("SKILLOS_OPENAI_TRANSCRIPTION_MODEL", "OPENAI_TRANSCRIPTION_MODEL"))

    # Which provider handles chat/vision calls: "openai" or "hf" (Hugging Face Inference Providers).
    ai_provider: Literal["openai", "hf"] = "openai"
    # Hugging Face. HF_TOKEN is also read without the prefix.
    hf_token: str | None = Field(default=None, validation_alias=AliasChoices("SKILLOS_HF_TOKEN", "HF_TOKEN"))
    hf_model: str | None = None  # a vision-capable chat model, e.g. Qwen/Qwen2.5-VL-72B-Instruct
    hf_base_url: str = "https://router.huggingface.co/v1"

    # Local transcription with faster-whisper (e.g. "small"). Takes precedence over OpenAI transcription.
    whisper_model: str | None = None

    # Validation thresholds (deterministic, not AI-controlled).
    visual_confidence_threshold: float = 0.8
    extraction_confidence_warning: float = 0.6

    seed_demo_data: bool = True

    @property
    def is_production(self) -> bool:
        return self.env == "production"

    @property
    def allowed_origins(self) -> list[str]:
        extra = [o.strip().rstrip("/") for o in self.cors_origins.split(",") if o.strip()]
        base = [self.public_web_url.rstrip("/")]
        if not self.is_production:
            base += ["http://localhost:5173", "http://127.0.0.1:5173"]
        return list(dict.fromkeys(base + extra))


def production_problems(s: Settings) -> list[str]:
    """Settings that are unsafe in production. Startup refuses to run with any of them."""
    problems = []
    if s.jwt_secret == DEV_JWT_SECRET or s.jwt_secret.startswith("change-me") or len(s.jwt_secret) < 32:
        problems.append("SKILLOS_JWT_SECRET must be a random string of at least 32 characters")
    if s.database_url.startswith("sqlite"):
        problems.append("SKILLOS_DATABASE_URL must point at PostgreSQL, not SQLite")
    if s.seed_demo_data:
        problems.append("SKILLOS_SEED_DEMO_DATA must be false (demo accounts have a published password)")
    if s.auto_create_schema:
        problems.append("SKILLOS_AUTO_CREATE_SCHEMA must be false; run `alembic upgrade head` to migrate")
    if not s.public_web_url.startswith("https://"):
        problems.append("SKILLOS_PUBLIC_WEB_URL must be an https:// URL")
    return problems


@lru_cache
def get_settings() -> Settings:
    s = Settings()
    if s.is_production and (problems := production_problems(s)):
        raise RuntimeError("Unsafe production configuration:\n  - " + "\n  - ".join(problems))
    return s
