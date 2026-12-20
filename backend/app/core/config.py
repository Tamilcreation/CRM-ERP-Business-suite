"""Centralized application configuration powered by Pydantic Settings."""

import secrets
from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL

_EPHEMERAL_LOCAL_JWT_KEY = secrets.token_urlsafe(48)


class Settings(BaseSettings):
    """Typed environment configuration for API, workers, and database layers."""

    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=True,
    )

    # Application
    APP_NAME: str = "Business Suite"
    APP_VERSION: str = "0.1.0"
    APP_ENV: Literal["development", "test", "staging", "production"] = "development"
    DEBUG: bool = False
    API_V1_PREFIX: str = "/api/v1"
    LOG_LEVEL: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    LOG_FORMAT: Literal["json", "console"] = "json"
    BACKEND_HOST: str = "127.0.0.1"
    BACKEND_PORT: int = 8000
    BACKEND_RELOAD: bool = False

    # CORS & Trusted Proxies (AUTH-03)
    ALLOWED_ORIGINS: list[str] = Field(
        default_factory=lambda: ["http://localhost:3000", "http://localhost:8080"]
    )
    TRUSTED_PROXY_CIDRS: list[str] = Field(
        default_factory=lambda: ["127.0.0.1/32", "::1/128"]
    )

    # Security & Cookie Authentication
    JWT_SECRET_KEY: SecretStr | None = None
    JWT_ALGORITHM: Literal["HS256", "HS384", "HS512"] = "HS256"
    JWT_AUDIENCE: str = "business-suite-api"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 15
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7
    ACCESS_COOKIE_NAME: str = "bs_access_token"
    REFRESH_COOKIE_NAME: str = "bs_refresh_token"
    COOKIE_SECURE: bool = False
    COOKIE_SAMESITE: Literal["lax", "strict", "none"] = "lax"
    COOKIE_DOMAIN: str | None = None
    CSRF_COOKIE_NAME: str = "bs_csrf_token"
    CSRF_HEADER_NAME: str = "X-CSRF-Token"
    LOGIN_RATE_LIMIT_ATTEMPTS: int = 10
    LOGIN_RATE_LIMIT_WINDOW_SECONDS: int = 300
    INVITATION_ACCEPT_RATE_LIMIT_ATTEMPTS: int = 10
    INVITATION_ACCEPT_RATE_LIMIT_WINDOW_SECONDS: int = 300
    INVITATION_EXPIRE_HOURS: int = 72
    PASSWORD_MIN_LENGTH: int = 12

    # PostgreSQL + pgvector (Runtime vs Migration vs Read-Only Tenant Discovery role separation)
    POSTGRES_HOST: str = "localhost"
    POSTGRES_PORT: int = 5432
    POSTGRES_DB: str = "business_suite"
    APP_DB_USER: str = "app_runtime"
    APP_DB_PASSWORD: SecretStr = Field(default=SecretStr(""))
    MIGRATION_DB_USER: str = "db_migrator"
    MIGRATION_DB_PASSWORD: SecretStr = Field(default=SecretStr(""))
    TENANT_DISCOVERY_DB_USER: str = "tenant_discovery"
    TENANT_DISCOVERY_DB_PASSWORD: SecretStr = Field(default=SecretStr(""))
    DATABASE_URL: SecretStr | None = None
    MIGRATION_DATABASE_URL: SecretStr | None = None
    DB_POOL_SIZE: int = 10
    DB_MAX_OVERFLOW: int = 20
    DB_POOL_TIMEOUT_SECONDS: int = 30
    DB_ECHO_SQL: bool = False

    # Redis & Celery
    REDIS_URL: str = "redis://localhost:6379/0"
    CRM_REPORT_EXPORT_REQUIRE_REDIS: bool = False
    CELERY_BROKER_URL: str = "redis://localhost:6379/1"
    CELERY_RESULT_BACKEND: str = "redis://localhost:6379/2"

    # S3 / MinIO Object Storage
    STORAGE_PROVIDER: Literal["s3", "minio"] = "minio"
    S3_ENDPOINT_URL: str | None = None
    S3_REGION: str = "us-east-1"
    S3_BUCKET_NAME: str = "business-suite-documents"
    S3_ACCESS_KEY_ID: str | None = None
    S3_SECRET_ACCESS_KEY: SecretStr | None = None

    # Transactional Email (INV-03)
    EMAIL_BACKEND: Literal["console", "smtp"] = "console"
    FRONTEND_BASE_URL: str = "http://localhost:3000"
    SMTP_HOST: str | None = None
    SMTP_PORT: int = 587
    SMTP_USERNAME: str | None = None
    SMTP_PASSWORD: SecretStr | None = None
    SMTP_FROM_EMAIL: str = "no-reply@business-suite.local"
    SMTP_USE_TLS: bool = True

    @field_validator("DATABASE_URL", "MIGRATION_DATABASE_URL", mode="before")
    @classmethod
    def _empty_dsn_to_none(cls, value: object) -> object:
        """Treat empty string DSN overrides (e.g., from Docker Compose) as unset."""
        if isinstance(value, str) and value.strip() == "":
            return None
        return value

    def _build_postgres_url(self, username: str, password: str) -> str:
        """Build URL-encoded SQLAlchemy psycopg v3 DSN safely without raw string interpolation."""
        return URL.create(
            drivername="postgresql+psycopg",
            username=username,
            password=password or None,
            host=self.POSTGRES_HOST,
            port=self.POSTGRES_PORT,
            database=self.POSTGRES_DB,
        ).render_as_string(hide_password=False)

    @property
    def sqlalchemy_database_url(self) -> str:
        """Return runtime async SQLAlchemy DSN using the non-owner app_runtime role."""
        if self.DATABASE_URL is not None:
            return self.DATABASE_URL.get_secret_value()
        return self._build_postgres_url(
            self.APP_DB_USER,
            self.APP_DB_PASSWORD.get_secret_value(),
        )

    @property
    def migration_database_url(self) -> str:
        """Return Alembic migration DSN using the dedicated db_migrator role."""
        if self.MIGRATION_DATABASE_URL is not None:
            return self.MIGRATION_DATABASE_URL.get_secret_value()
        return self._build_postgres_url(
            self.MIGRATION_DB_USER,
            self.MIGRATION_DB_PASSWORD.get_secret_value(),
        )

    def redacted_database_target(self) -> str:
        """Return safe host/port/db/user description without exposing credentials."""
        return (
            f"postgresql+psycopg://{self.APP_DB_USER}@{self.POSTGRES_HOST}"
            f":{self.POSTGRES_PORT}/{self.POSTGRES_DB}"
        )

    @property
    def effective_jwt_secret(self) -> str:
        """Return configured JWT signing key or an ephemeral non-prod key."""
        if self.JWT_SECRET_KEY is not None:
            secret = self.JWT_SECRET_KEY.get_secret_value()
            if secret and "replace-with" not in secret:
                return secret
        if self.APP_ENV in {"staging", "production"}:
            raise ValueError("JWT_SECRET_KEY must be configured in staging and production.")
        return _EPHEMERAL_LOCAL_JWT_KEY

    @model_validator(mode="after")
    def validate_security_invariants(self) -> "Settings":
        """Enforce cookie and production security invariants across environments."""
        if self.COOKIE_SAMESITE == "none" and not self.COOKIE_SECURE:
            raise ValueError(
                "COOKIE_SECURE must be True whenever COOKIE_SAMESITE is 'none'."
            )

        if self.APP_ENV in {"staging", "production"}:
            if self.DEBUG:
                raise ValueError("DEBUG must be False in staging and production environments.")
            if not self.COOKIE_SECURE:
                raise ValueError("COOKIE_SECURE must be True in staging and production.")
            if "*" in self.ALLOWED_ORIGINS:
                raise ValueError("Wildcard CORS origins are not permitted in staging/production.")
            secret = self.JWT_SECRET_KEY.get_secret_value() if self.JWT_SECRET_KEY else ""
            if len(secret) < 32 or "replace-with" in secret:
                raise ValueError(
                    "JWT_SECRET_KEY must be set to a strong >=32-char secret in staging/production."
                )
            if self.EMAIL_BACKEND == "smtp" and not self.SMTP_HOST:
                raise ValueError("SMTP_HOST must be configured when EMAIL_BACKEND is 'smtp'.")
        return self


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings instance (disabling `.env` in QA/strict mode)."""
    import os

    if os.getenv("DISABLE_DOTENV") == "1" or os.getenv("QA_MODE") == "1":
        return Settings(_env_file=None)
    return Settings()
