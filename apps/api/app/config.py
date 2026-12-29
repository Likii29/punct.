from functools import lru_cache
from typing import Literal

from pydantic import SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", env_ignore_empty=True)

    environment: Literal["development", "test", "production"] = "development"
    database_url: SecretStr
    # Supabase's transaction pooler (port 6543) cannot use prepared statements.
    database_pooled: bool = False

    supabase_url: str
    # Only for projects still on the legacy shared secret. Current projects use JWKS.
    supabase_jwt_secret: SecretStr | None = None

    web_url: str = "http://localhost:3000"
    redis_url: SecretStr | None = None
    # Set true only behind a proxy that overwrites X-Forwarded-For.
    trust_proxy: bool = False

    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_username: str | None = None
    smtp_password: SecretStr | None = None
    smtp_starttls: bool = True
    email_from: str | None = None

    # Files: local disk for development, Supabase Storage in production.
    storage_backend: Literal["local", "supabase"] = "local"
    storage_path: str = ".storage"
    storage_bucket: str = "punct"
    supabase_service_key: SecretStr | None = None

    # Signs file links and guest sessions, and encrypts integration tokens.
    app_secret: SecretStr = SecretStr("local-development-secret-change-me")

    openai_api_key: SecretStr | None = None
    openai_base_url: str | None = None
    openai_model: str = "gpt-5.6-terra"
    openai_transcribe_model: str = "gpt-transcribe"

    livekit_url: str | None = None
    livekit_api_key: str | None = None
    livekit_api_secret: SecretStr | None = None
    # Recording writes to any S3-compatible bucket.
    recording_s3_bucket: str | None = None
    recording_s3_endpoint: str | None = None
    recording_s3_region: str | None = None
    recording_s3_access_key: str | None = None
    recording_s3_secret: SecretStr | None = None

    google_client_id: str | None = None
    google_client_secret: SecretStr | None = None
    zoom_client_id: str | None = None
    zoom_client_secret: SecretStr | None = None
    zoom_webhook_secret: SecretStr | None = None
    whatsapp_app_secret: SecretStr | None = None
    whatsapp_verify_token: SecretStr | None = None
    whatsapp_graph_version: str = "v26.0"
    # Public address of this API, for OAuth redirects and webhooks.
    api_url: str = "http://localhost:8000"

    @property
    def livekit_configured(self) -> bool:
        return bool(self.livekit_url and self.livekit_api_key and self.livekit_api_secret)

    @property
    def recording_configured(self) -> bool:
        return bool(
            self.livekit_configured
            and self.recording_s3_bucket
            and self.recording_s3_access_key
            and self.recording_s3_secret
        )

    @property
    def issuer(self) -> str:
        return f"{self.supabase_url.rstrip('/')}/auth/v1"

    @property
    def email_configured(self) -> bool:
        return bool(self.smtp_host and self.email_from)

    @model_validator(mode="after")
    def production_guards(self) -> "Settings":
        if self.environment == "production":
            for name in ("supabase_url", "web_url"):
                if not getattr(self, name).startswith("https://"):
                    raise ValueError(f"{name.upper()} must use https in production")
            if self.redis_url is None:
                raise ValueError("REDIS_URL is required in production for shared rate limits")
            if (
                len(self.app_secret.get_secret_value()) < 32
                or "local-development" in self.app_secret.get_secret_value()
            ):
                raise ValueError("APP_SECRET must be a random value of at least 32 characters")
            if self.storage_backend != "supabase" or not self.supabase_service_key:
                raise ValueError("Production needs STORAGE_BACKEND=supabase and SUPABASE_SERVICE_KEY")
            if not self.api_url.startswith("https://"):
                raise ValueError("API_URL must use https in production")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
